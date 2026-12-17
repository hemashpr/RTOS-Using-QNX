"""
QNX EADI dashboard
======================

Windows host display for QNX Neutrino / Raspberry Pi 5 attitude telemetry.

Install:
    py -m pip install pygame-ce

Run:
    py eadi.py

Keys:
    F11  fullscreen        ESC  quit

Network:
    TCP server 0.0.0.0:8080
    Current QNX packet (one newline-terminated CSV record, 9 fields):
        seq,monotonic_ns,pitch_deg,roll_deg,pitch_rate_deg_s,roll_rate_deg_s,
        yaw_rate_deg_s,temp_c,pressure_pa

    Also accepted:
        seq,monotonic_ns,pitch_deg,roll_deg,pitch_rate,roll_rate,yaw_rate   (7 fields)
        pitch_deg,roll_deg,pitch_rate,roll_rate,yaw_rate                    (legacy, 5 fields)

Legacy packets are clearly marked LEGACY and do not provide sequence/timestamp
metrics. QNX sends 0.00 for temp/pressure when no BMP280 is detected; the
dashboard clears the readout in that case. The dashboard does not infer
heading or absolute yaw.

This is a laboratory attitude-display prototype, not certified avionics equipment.
"""
from __future__ import annotations

import csv
import math
import socket
from pathlib import Path
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Optional

import pygame


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

HOST = "0.0.0.0"
PORT = 8080
FPS = 60
STALE_AFTER_S = 0.60
MAX_LINE_BYTES = 512
MAX_BUFFER_BYTES = 8192

# Physical plausibility limits. These are packet sanity checks, not sensor
# accuracy specifications.
PITCH_LIMIT_DEG = 90.0
ROLL_LIMIT_DEG = 180.0
RATE_LIMIT_DPS = 1500.0
STATUS_DEADBAND_DEG = 1.5
BANK_DEADBAND_DEG = 2.0

# BMP280 measurement sanity limits (datasheet range).
PRESS_MIN_PA = 30000.0    # 300 hPa
PRESS_MAX_PA = 110000.0   # 1100 hPa
TEMP_MIN_C = -40.0
TEMP_MAX_C = 85.0

# Display palette
BLACK = (4, 7, 10)
PANEL = (12, 18, 24)
PANEL_EDGE = (75, 91, 104)
WHITE = (238, 243, 246)
MUTED = (145, 159, 170)
SKY = (25, 105, 176)
GROUND = (105, 61, 35)
HORIZON = (250, 250, 245)
YELLOW = (255, 220, 35)
RED = (255, 75, 70)
GREEN = (75, 220, 145)
CYAN = (90, 205, 225)

lock = threading.Lock()
stop_event = threading.Event()


@dataclass
class Telemetry:
    pitch: float = 0.0
    roll: float = 0.0
    pitch_rate: float = 0.0
    roll_rate: float = 0.0
    yaw_rate: float = 0.0
    temp_c: Optional[float] = None
    press_pa: Optional[float] = None
    seq: Optional[int] = None
    source_ns: Optional[int] = None
    received_at: float = 0.0
    valid: bool = False
    protocol: str = "NONE"
    peer: str = ""
    accepted: int = 0
    rejected: int = 0
    sequence_gaps: int = 0
    last_seq: Optional[int] = None
    last_error: str = ""

state = Telemetry()
arrival_intervals = deque(maxlen=600)
receiver_status = {
    "listening": False,
    "error": "",
    "connected": False,
}
metrics_lock = threading.Lock()

# Export history stores every accepted incoming packet for this application
# session. Rows are normalised to the current nine-column CSV schema.
# The original wire values are retained (including the sender roll sign).
EXPORT_COLUMNS = (
    "seq", "monotonic_ns", "pitch_deg", "roll_deg",
    "pitch_rate_deg_s", "roll_rate_deg_s", "yaw_rate_deg_s",
    "temp_c", "pressure_pa",
)
export_history = []
export_history_lock = threading.Lock()

# ---------------------------------------------------------------------------
# Telemetry parsing and receiver
# ---------------------------------------------------------------------------

def parse_packet(raw: bytes):
    """Return a validated packet dictionary or raise ValueError."""
    try:
        line = raw.decode("ascii").strip()
    except UnicodeDecodeError as exc:
        raise ValueError("non-ASCII packet") from exc

    if not line:
        raise ValueError("empty packet")

    fields = [part.strip() for part in line.split(",")]
    temp_c = None
    press_pa = None

    # Current QNX sender:
    # seq, ns, pitch, roll, p-rate, r-rate, y-rate,
    # temp_c, pressure_pa (9 fields).
    if len(fields) == 9:
        try:
            seq = int(fields[0], 10)
            source_ns = int(fields[1], 10)
            pitch, roll, pr, rr, yr, temp_c, press_pa = map(float, fields[2:])
        except (TypeError, ValueError) as exc:
            raise ValueError("bad 9-field packet") from exc
        protocol = "CSV-9F"
    # seq, monotonic_ns, pitch, roll, p-rate, r-rate, y-rate
    elif len(fields) == 7:
        try:
            seq = int(fields[0], 10)
            source_ns = int(fields[1], 10)
            pitch, roll, pr, rr, yr = map(float, fields[2:])
        except (TypeError, ValueError) as exc:
            raise ValueError("bad 7-field packet") from exc
        protocol = "SEQ+TIME"
    # Earlier project packet: pitch, roll, p-rate, r-rate, y-rate
    elif len(fields) == 5:
        try:
            pitch, roll, pr, rr, yr = map(float, fields)
        except (TypeError, ValueError) as exc:
            raise ValueError("bad legacy 5-field packet") from exc
        seq = None
        source_ns = None
        protocol = "LEGACY"
    else:
        raise ValueError(f"expected 9 or 7 fields (or legacy 5), got {len(fields)}")

    values = (pitch, roll, pr, rr, yr)
    if not all(math.isfinite(value) for value in values):
        raise ValueError("NaN or infinite value")
    if seq is not None and seq < 0:
        raise ValueError("negative sequence number")
    if source_ns is not None and source_ns < 0:
        raise ValueError("negative monotonic timestamp")
    if abs(pitch) > PITCH_LIMIT_DEG:
        raise ValueError("pitch outside physical display range")
    if abs(roll) > ROLL_LIMIT_DEG:
        raise ValueError("roll outside physical display range")
    if any(abs(value) > RATE_LIMIT_DPS for value in (pr, rr, yr)):
        raise ValueError("angular rate outside sanity limit")

    if protocol == "CSV-9F":
        if not (math.isfinite(temp_c) and math.isfinite(press_pa)):
            raise ValueError("NaN or infinite barometer value")
        if press_pa == 0.0:
            # The QNX side sends 0 when no BMP280 was found: no barometer data.
            temp_c = None
            press_pa = None
        else:
            if not PRESS_MIN_PA <= press_pa <= PRESS_MAX_PA:
                raise ValueError("pressure outside sensor range")
            if not TEMP_MIN_C <= temp_c <= TEMP_MAX_C:
                raise ValueError("temperature outside sensor range")

    return {
        "seq": seq,
        "source_ns": source_ns,
        "pitch": pitch,
        "roll": roll,
        "pitch_rate": pr,
        "roll_rate": rr,
        "yaw_rate": yr,
        "temp_c": temp_c,
        "press_pa": press_pa,
        "protocol": protocol,
    }


def export_row_from_raw(raw: bytes):
    """Keep the sender's original values in the nine-column export schema."""
    fields = [part.strip() for part in raw.decode("ascii").strip().split(",")]
    if len(fields) == 9:
        return tuple(fields)
    if len(fields) == 7:
        return tuple(fields + ["", ""])
    if len(fields) == 5:
        return tuple(["", ""] + fields + ["", ""])
    raise ValueError("cannot export unsupported packet field count")


def export_csv():
    """Export every accepted packet received since this dashboard started."""
    with export_history_lock:
        rows = list(export_history)

    # Save beside this dashboard script so the export location is predictable.
    stamp = time.strftime("%Y%m%d_%H%M%S")
    unique = time.time_ns() % 1_000_000_000
    filename = f"QNX_EADI_telemetry_{stamp}_{unique:09d}.csv"
    output_path = Path(__file__).resolve().parent / filename
    try:
        with output_path.open("w", newline="", encoding="utf-8") as file:
            writer = csv.writer(file)
            writer.writerow(EXPORT_COLUMNS)
            writer.writerows(rows)
    except OSError as exc:
        print(f"[EADI] EXPORT FAILED: {exc}", flush=True)
        return

    print(f"[EADI] Exported {len(rows)} accepted packets to: {output_path}", flush=True)


def receiver_thread():
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        server.bind((HOST, PORT))
        server.listen(2)
        server.settimeout(0.5)
        with metrics_lock:
            receiver_status["listening"] = True
            receiver_status["error"] = ""
        print(f"[EADI] TCP listening on {HOST}:{PORT}", flush=True)
    except OSError as exc:
        with metrics_lock:
            receiver_status["error"] = str(exc)
        print(f"[EADI] FATAL: cannot bind TCP {PORT}: {exc}", flush=True)
        server.close()
        return

    try:
        while not stop_event.is_set():
            try:
                conn, address = server.accept()
            except socket.timeout:
                continue
            except OSError as exc:
                if not stop_event.is_set():
                    print(f"[EADI] accept error: {exc}", flush=True)
                continue

            peer = f"{address[0]}:{address[1]}"
            print(f"[EADI] client connected: {peer}", flush=True)
            with metrics_lock:
                receiver_status["connected"] = True

            with lock:
                state.valid = False
                state.peer = peer

            conn.settimeout(0.5)
            buffer = b""
            try:
                with conn:
                    while not stop_event.is_set():
                        try:
                            chunk = conn.recv(2048)
                        except socket.timeout:
                            continue
                        if not chunk:
                            break
                        buffer += chunk
                        if len(buffer) > MAX_BUFFER_BYTES:
                            # Keep the newest tail, then resynchronise at newline.
                            buffer = buffer[-MAX_BUFFER_BYTES:]
                            if b"\n" not in buffer:
                                buffer = b""
                                with lock:
                                    state.rejected += 1
                                    state.last_error = "receive buffer overflow"

                        while b"\n" in buffer:
                            raw, buffer = buffer.split(b"\n", 1)
                            if len(raw) > MAX_LINE_BYTES:
                                with lock:
                                    state.rejected += 1
                                    state.last_error = "packet line too long"
                                continue
                            try:
                                packet = parse_packet(raw)
                            except ValueError as exc:
                                with lock:
                                    state.rejected += 1
                                    state.last_error = str(exc)
                                continue

                            # Preserve the original wire fields for export.
                            # This happens only after parse_packet() accepts the packet.
                            with export_history_lock:
                                export_history.append(export_row_from_raw(raw))

                            now = time.monotonic()
                            with lock:
                                if packet["seq"] is not None:
                                    if state.last_seq is not None:
                                        delta = (packet["seq"] - state.last_seq) & 0xFFFFFFFF
                                        if 1 < delta < 0x80000000:
                                            state.sequence_gaps += delta - 1
                                    state.last_seq = packet["seq"]
                                state.pitch = packet["pitch"]
                                state.roll = packet["roll"]
                                state.pitch_rate = packet["pitch_rate"]
                                state.roll_rate = packet["roll_rate"]
                                state.yaw_rate = packet["yaw_rate"]
                                state.temp_c = packet["temp_c"]
                                state.press_pa = packet["press_pa"]
                                state.seq = packet["seq"]
                                state.source_ns = packet["source_ns"]
                                state.protocol = packet["protocol"]
                                state.received_at = now
                                state.valid = True
                                state.accepted += 1
                                state.last_error = ""
                            with metrics_lock:
                                arrival_intervals.append(now)

            except OSError as exc:
                print(f"[EADI] client socket error: {exc}", flush=True)
            finally:
                with lock:
                    state.valid = False
                with metrics_lock:
                    receiver_status["connected"] = False
                print("[EADI] client disconnected; waiting for reconnect", flush=True)

    finally:
        server.close()
        with metrics_lock:
            receiver_status["listening"] = False


def snapshot():
    with lock:
        copied = Telemetry(**state.__dict__)
    now = time.monotonic()
    fresh = copied.valid and (now - copied.received_at) <= STALE_AFTER_S
    age = (now - copied.received_at) if copied.received_at else math.inf
    with metrics_lock:
        status = dict(receiver_status)
        intervals = list(arrival_intervals)
    return copied, fresh, age, status, intervals


# ---------------------------------------------------------------------------
# Drawing primitives
# ---------------------------------------------------------------------------

def text(surface, font, value, color, center=None, topleft=None):
    image = font.render(str(value), True, color)
    if center is not None:
        rect = image.get_rect(center=center)
    else:
        rect = image.get_rect(topleft=topleft)
    surface.blit(image, rect)
    return rect


def panel(surface, rect, fill=PANEL, edge=PANEL_EDGE, width=1, radius=7):
    pygame.draw.rect(surface, fill, rect, border_radius=radius)
    pygame.draw.rect(surface, edge, rect, width, border_radius=radius)


def draw_attitude_ball(surface, center, radius, pitch, roll, fonts):
    """Clipped circular attitude indicator with a conventional moving horizon."""
    cx, cy = center
    diameter = radius * 2
    ball = pygame.Surface((diameter, diameter), pygame.SRCALPHA)
    # Draw a large plane in local coordinates. The clip circle prevents any
    # unbounded fill or full-screen brown/blue artefact at extreme pitch.
    extent = diameter * 3
    local_center = extent // 2
    plane = pygame.Surface((extent, extent))
    # Fit the full +/-90 degree pitch reference inside the circular field.
    # The horizon translation and ladder share the same angular scale.
    px_per_degree = radius / 90.0
    pitch_px = max(-radius, min(radius, pitch * px_per_degree))
    horizon_y = int(local_center + pitch_px)
    plane.fill(SKY)
    pygame.draw.rect(
        plane, GROUND,
        (0, horizon_y, extent, max(0, extent - horizon_y))
    )
    pygame.draw.line(plane, HORIZON, (0, horizon_y), (extent, horizon_y), 3)

    # Pitch ladder is fixed to the earth/sky plane and rotates with bank.
    for degrees in range(-90, 91, 5):
        if degrees == 0:
            continue
        y = int(horizon_y - degrees * px_per_degree)
        if not 0 <= y < extent:
            continue
        major = degrees % 10 == 0
        half = 58 if major else 28
        gap = 13
        color = WHITE
        pygame.draw.line(plane, color, (local_center-half, y),
                         (local_center-gap, y), 2)
        pygame.draw.line(plane, color, (local_center+gap, y),
                         (local_center+half, y), 2)
        if major:
            label = str(abs(degrees))
            text(plane, fonts["ladder"], label, WHITE,
                 center=(local_center-half-17, y))
            text(plane, fonts["ladder"], label, WHITE,
                 center=(local_center+half+17, y))

    rotated = pygame.transform.rotate(plane, roll)
    ball.blit(rotated, rotated.get_rect(center=(radius, radius)))

    mask = pygame.Surface((diameter, diameter), pygame.SRCALPHA)
    pygame.draw.circle(mask, (255, 255, 255, 255), (radius, radius), radius)
    ball.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
    surface.blit(ball, (cx-radius, cy-radius))
    pygame.draw.circle(surface, WHITE, center, radius, 3)

    # Bank-angle scale: fixed to the instrument; pointer follows measured roll.
    # Keep the existing attitude-ball size and position unchanged.
    scale_radius = radius - 16

    # Fine graduations every 5 degrees, stronger marks every 10 degrees,
    # and the longest marks at +/-30 and +/-60 degrees.
    for mark in range(-60, 61, 5):
        angle = math.radians(90 - mark)
        major = (mark % 10 == 0)
        reference = abs(mark) in (30, 60)
        tick_length = 15 if reference else (11 if major else 6)
        outer_x = cx + math.cos(angle) * scale_radius
        outer_y = cy - math.sin(angle) * scale_radius
        inner_x = cx + math.cos(angle) * (scale_radius - tick_length)
        inner_y = cy - math.sin(angle) * (scale_radius - tick_length)
        pygame.draw.line(
            surface, WHITE,
            (round(outer_x), round(outer_y)),
            (round(inner_x), round(inner_y)),
            3 if reference else (2 if major else 1)
        )

        # Numeric bank references at 30 and 60 degrees on both sides.
        if reference:
            label_radius = scale_radius - 27
            label_x = cx + math.cos(angle) * label_radius
            label_y = cy - math.sin(angle) * label_radius
            label = fonts["ladder"].render(str(abs(mark)), True, WHITE)
            surface.blit(
                label,
                label.get_rect(center=(round(label_x), round(label_y)))
            )

    # Fixed zero-bank index at the top of the scale.
    zero_y = cy - scale_radius
    pygame.draw.polygon(surface, YELLOW, (
        (cx, round(zero_y + 2)),
        (cx - 7, round(zero_y - 9)),
        (cx + 7, round(zero_y - 9))
    ))

    # Moving bank pointer. Clamp only its displayed position to the scale;
    # the telemetry value and numeric roll readout remain untouched.
    displayed_roll = max(-60.0, min(60.0, roll))
    pointer_angle = math.radians(90 - displayed_roll)
    tip_radius = scale_radius
    base_radius = scale_radius + 13
    half_width = 8
    tip = (
        round(cx + math.cos(pointer_angle) * tip_radius),
        round(cy - math.sin(pointer_angle) * tip_radius)
    )
    base_x = cx + math.cos(pointer_angle) * base_radius
    base_y = cy - math.sin(pointer_angle) * base_radius
    tangent = pointer_angle + math.pi / 2
    left = (
        round(base_x + math.cos(tangent) * half_width),
        round(base_y - math.sin(tangent) * half_width)
    )
    right = (
        round(base_x - math.cos(tangent) * half_width),
        round(base_y + math.sin(tangent) * half_width)
    )
    pygame.draw.polygon(surface, BLACK, (tip, left, right))
    pygame.draw.polygon(surface, YELLOW, (tip, left, right), 2)

    # Fixed aircraft reference symbol.
    pygame.draw.line(surface, BLACK, (cx-78, cy), (cx-20, cy), 8)
    pygame.draw.line(surface, BLACK, (cx+20, cy), (cx+78, cy), 8)
    pygame.draw.line(surface, BLACK, (cx-20, cy), (cx, cy+15), 8)
    pygame.draw.line(surface, BLACK, (cx+20, cy), (cx, cy+15), 8)
    pygame.draw.line(surface, YELLOW, (cx-78, cy), (cx-20, cy), 3)
    pygame.draw.line(surface, YELLOW, (cx+20, cy), (cx+78, cy), 3)
    pygame.draw.line(surface, YELLOW, (cx-20, cy), (cx, cy+15), 3)
    pygame.draw.line(surface, YELLOW, (cx+20, cy), (cx, cy+15), 3)


def draw_rate_tape(surface, rect, value, label, fonts, side):
    x, y, width, height = rect
    panel(surface, rect, fill=(7, 12, 17), edge=PANEL_EDGE, radius=4)
    center_y = y + height // 2
    scale = (height - 36) / 200.0
    text(surface, fonts["small"], label, WHITE,
         center=(x + width // 2, y - 17))
    for tick in range(-100, 101, 10):
        yy = int(center_y - tick * scale)
        if side == "left":
            x1, x2 = x + width - 2, x + width - (18 if tick % 20 == 0 else 10)
            label_x = x + 3
        else:
            x1, x2 = x + 2, x + (18 if tick % 20 == 0 else 10)
            label_x = x + width - 35
        pygame.draw.line(surface, WHITE, (x1, yy), (x2, yy),
                         2 if tick % 20 == 0 else 1)
        if tick % 20 == 0:
            text(surface, fonts["tiny"], f"{tick:+d}" if tick else "0",
                 MUTED, topleft=(label_x, yy - 7))

    shown = max(-100.0, min(100.0, value))
    marker_y = int(center_y - shown * scale)
    pygame.draw.line(surface, YELLOW, (x+1, marker_y),
                     (x+width-1, marker_y), 3)
    # Slim readout; it does not cover most of the tape.
    box = pygame.Rect(x + 5, center_y - 13, width - 10, 26)
    pygame.draw.rect(surface, BLACK, box)
    pygame.draw.rect(surface, YELLOW, box, 1)
    text(surface, fonts["tiny"], f"{shown:+.1f}", YELLOW, center=box.center)


def draw_attitude_readouts(surface, cx, y, telemetry, fresh, fonts):
    box_w, box_h, gap = 190, 48, 16
    left = cx - box_w - gap // 2
    right = cx + gap // 2
    for x in (left, right):
        panel(surface, (x, y, box_w, box_h))
    if fresh:
        text(surface, fonts["value"], f"PITCH {telemetry.pitch:+.1f}°",
             WHITE, center=(left + box_w//2, y + box_h//2))
        text(surface, fonts["value"], f"ROLL  {telemetry.roll:+.1f}°",
             WHITE, center=(right + box_w//2, y + box_h//2))
    else:
        text(surface, fonts["value"], "PITCH  --.-°", MUTED,
             center=(left + box_w//2, y + box_h//2))
        text(surface, fonts["value"], "ROLL  --.-°", MUTED,
             center=(right + box_w//2, y + box_h//2))


# Last-known BMP280 values remain visible during brief packet interruptions.
baro_display = {
    "temp_c": None, "press_pa": None,
    "last_source_ns": None
}


def update_baro_display(telemetry, fresh):
    """Latch BMP280 temperature and pressure from the latest valid packet."""
    if not fresh or telemetry.source_ns is None:
        return

    if baro_display["last_source_ns"] == telemetry.source_ns:
        return

    baro_display["last_source_ns"] = telemetry.source_ns

    if telemetry.temp_c is not None:
        baro_display["temp_c"] = telemetry.temp_c
    if telemetry.press_pa is not None:
        baro_display["press_pa"] = telemetry.press_pa


def draw_baro_metrics(surface, fonts):
    left_x = 28
    text(surface, fonts["tiny"], "TEMP", MUTED, topleft=(left_x, 82))
    text(surface, fonts["tiny"], "PRESS", MUTED, topleft=(left_x, 132))

    if baro_display["temp_c"] is not None:
        text(surface, fonts["small"], f"{baro_display['temp_c']:.1f} °C",
             WHITE, topleft=(left_x, 101))
    if baro_display["press_pa"] is not None:
        text(surface, fonts["small"], f"{baro_display['press_pa']/100.0:.2f} hPa",
             WHITE, topleft=(left_x, 151))

def draw_status(surface, cx, y, telemetry, fresh, fonts, width):
    if not fresh:
        text(surface, fonts["status"], "DATA INVALID", RED, center=(cx, y))
        return

    indications = []
    if telemetry.pitch > STATUS_DEADBAND_DEG:
        indications.append("NOSE UP")
    elif telemetry.pitch < -STATUS_DEADBAND_DEG:
        indications.append("NOSE DOWN")
    if telemetry.roll > BANK_DEADBAND_DEG:
        indications.append("BANKING RIGHT")
    elif telemetry.roll < -BANK_DEADBAND_DEG:
        indications.append("BANKING LEFT")

    if indications:
        text(surface, fonts["status"], "     ".join(indications),
             YELLOW, center=(cx, y))


def export_button_rect(width):
    """Position of the added EXPORT control in the top-right corner."""
    return pygame.Rect(max(8, width - 104), 18, 88, 28)


def draw_export_button(surface, fonts):
    """Draw the small red CSV export button."""
    rect = export_button_rect(surface.get_width())
    pygame.draw.rect(surface, RED, rect, border_radius=5)
    pygame.draw.rect(surface, WHITE, rect, 1, border_radius=5)
    text(surface, fonts["tiny"], "EXPORT", WHITE, center=rect.center)
    return rect


def draw_status_band(surface, width, telemetry, fresh, age, status, intervals,
                     fonts, left_tape_x, tape_y, tape_h):
    """Unboxed avionics-style diagnostics with two distinct information groups."""
    # TCP and DATA are a compact vertical annunciator column beside the P tape.
    col_x = max(18, left_tape_x - 132)
    col_y = tape_y + max(12, tape_h // 2 - 58)

    if status.get("error"):
        tcp_value, tcp_color = "ERROR", RED
    elif status.get("connected"):
        tcp_value, tcp_color = "CONNECTED", GREEN
    elif status.get("listening"):
        tcp_value, tcp_color = "LISTENING", GREEN
    else:
        tcp_value, tcp_color = "OFF", RED

    if fresh:
        data_value, data_color = "VALID", GREEN
    elif status.get("listening"):
        data_value, data_color = "STALE / WAIT", YELLOW
    else:
        data_value, data_color = "OFF", RED

    for index, (label, value, color) in enumerate((
        ("TCP", tcp_value, tcp_color),
        ("DATA", data_value, data_color),
    )):
        yy = col_y + index * 76
        text(surface, fonts["small"], label, WHITE, topleft=(col_x, yy))
        text(surface, fonts["small"], value, WHITE, topleft=(col_x, yy + 23))

    # Receiver-side protocol, packet rate and arrival jitter. These remain
    # unboxed and grouped in a single aligned row above the attitude instrument.
    proto = ("SEQ+TIME" if telemetry.protocol == "SEQ+TIME" else
             (telemetry.protocol if telemetry.protocol != "NONE" else "--"))
    rx_hz = 0.0
    jitter_ms = 0.0
    if len(intervals) >= 2:
        deltas = [b - a for a, b in zip(intervals[-121:-1], intervals[-120:])]
        positive = [d for d in deltas if d > 0]
        if positive:
            mean_dt = sum(positive) / len(positive)
            rx_hz = 1.0 / mean_dt
            jitter_ms = math.sqrt(
                sum((d - mean_dt) ** 2 for d in positive) / len(positive)
            ) * 1000.0

    top_items = (
        ("PROTO", proto),
        ("HOST RX", f"{rx_hz:.1f} Hz"),
        ("RX JIT", f"{jitter_ms:.2f} ms"),
    )
    right_margin = 28
    gap = 34
    widths = [max(fonts["tiny"].size(a)[0], fonts["tiny"].size(b)[0])
              for a, b in top_items]
    total = sum(widths) + gap * (len(widths) - 1)
    x = max(left_tape_x + 100, width - right_margin - total)
    for (label, value), item_width in zip(top_items, widths):
        text(surface, fonts["tiny"], label, MUTED, topleft=(x, 82))
        text(surface, fonts["small"], value, WHITE, topleft=(x, 101))
        x += item_width + gap

    # Packet counters form a clean vertical right-hand column: one metric per row.
    counter_x = width - 145
    counter_y = 151
    for index, (label, value) in enumerate((
        ("RX", telemetry.accepted),
        ("REJECT", telemetry.rejected),
        ("SEQ GAPS", telemetry.sequence_gaps),
    )):
        yy = counter_y + index * 43
        text(surface, fonts["tiny"], label, MUTED, topleft=(counter_x, yy))
        text(surface, fonts["small"], str(value), WHITE,
             topleft=(counter_x, yy + 16))


# ---------------------------------------------------------------------------
# Main display loop
# ---------------------------------------------------------------------------

def build_fonts():
    return {
        "title": pygame.font.SysFont("consolas", 25, bold=True),
        "value": pygame.font.SysFont("consolas", 19, bold=True),
        "status": pygame.font.SysFont("consolas", 20, bold=True),
        "small": pygame.font.SysFont("consolas", 15, bold=True),
        "tiny": pygame.font.SysFont("consolas", 12, bold=True),
        "ladder": pygame.font.SysFont("consolas", 14, bold=True),
    }


def draw_frame(screen, telemetry, fresh, age, status, intervals, fonts):
    width, height = screen.get_size()
    screen.fill(BLACK)
    cx = width // 2

    text(screen, fonts["title"], "QNX EADI", WHITE,
         center=(cx, 32))
    draw_export_button(screen, fonts)
    # Responsive layout: keep the horizon central and reserve side columns
    # for angular-rate tapes.
    radius = int(max(145, min(245, height * 0.285, (width - 390) * 0.235)))
    radius = min(radius, max(120, (height - 240) // 2))
    cy = max(radius + 88, min(height - radius - 150, height // 2 - 12))

    tape_h = min(330, max(230, radius * 1.45))
    tape_y = cy - tape_h // 2
    tape_w = 76
    left_x = max(20, cx - radius - 135)
    right_x = min(width - tape_w - 20, cx + radius + 59)

    draw_status_band(screen, width, telemetry, fresh, age, status, intervals,
                     fonts, left_x, tape_y, tape_h)

    draw_rate_tape(screen, (left_x, tape_y, tape_w, tape_h),
                   telemetry.pitch_rate if fresh else 0.0,
                   "P (°/s)", fonts, "left")
    draw_rate_tape(screen, (right_x, tape_y, tape_w, tape_h),
                   telemetry.roll_rate if fresh else 0.0,
                   "R (°/s)", fonts, "right")

    draw_attitude_ball(screen, (cx, cy), radius,
                       telemetry.pitch if fresh else 0.0,
                       telemetry.roll if fresh else 0.0, fonts)

    readout_y = min(height - 112, cy + radius + 25)
    draw_attitude_readouts(screen, cx, readout_y, telemetry, fresh, fonts)
    draw_status(screen, cx, readout_y + 78, telemetry, fresh, fonts, width)

    update_baro_display(telemetry, fresh)
    draw_baro_metrics(screen, fonts)


def main():
    pygame.init()
    pygame.font.init()
    screen = pygame.display.set_mode((1280, 820), pygame.RESIZABLE)
    pygame.display.set_caption("QNX EADI ")
    clock = pygame.time.Clock()
    fonts = build_fonts()

    worker = threading.Thread(target=receiver_thread,
                              name="EADI-TCP-RX", daemon=True)
    worker.start()
    print("[EADI] Dashboard started. ESC = quit.", flush=True)

    running = True
    try:
        while running:
            clock.tick(FPS)
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    running = False
                elif event.type == pygame.KEYDOWN:
                    if event.key == pygame.K_ESCAPE:
                        running = False
                    elif event.key == pygame.K_F11:
                        pygame.display.toggle_fullscreen()
                elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                    if export_button_rect(screen.get_width()).collidepoint(event.pos):
                        export_csv()
                elif event.type == pygame.VIDEORESIZE:
                    # Recreate the resizable display surface explicitly.
                    screen = pygame.display.set_mode(event.size,
                                                     pygame.RESIZABLE)

            telemetry, fresh, age, status, _intervals = snapshot()
            draw_frame(screen, telemetry, fresh, age, status, _intervals, fonts)
            pygame.display.flip()
    except Exception:
        # Keep the traceback in the launching terminal rather than silently
        # disappearing behind a black SDL window.
        import traceback
        traceback.print_exc()
        raise
    finally:
        stop_event.set()
        pygame.quit()


if __name__ == "__main__":
    main()