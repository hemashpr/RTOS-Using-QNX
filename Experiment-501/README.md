# Experiment-501 — QNX Real-Time Attitude System

## Student details

| Item | Details |
|---|---|
| Name | Hemash K |
| Register number | 212225050015 |
| Project title | QNX Real-Time Attitude System |
| Target platform | Raspberry Pi 5 running QNX Neutrino 8 |
| Host platform | Windows PC running the Python/Pygame EADI dashboard |

## Project overview

This project develops an embedded inertial attitude-monitoring prototype on Raspberry Pi 5 using QNX Neutrino RTOS. An MPU6500 six-axis IMU supplies accelerometer and gyroscope measurements for pitch and roll estimation. A BMP280 supplies temperature and pressure readings. The QNX application schedules sensor acquisition, attitude processing, telemetry transmission and supervision as separate concurrent activities. A Windows host receives the telemetry over TCP and displays the estimated attitude through a Pygame Electronic Attitude Director Indicator (EADI).

The work is an open-loop attitude-estimation and virtual EADI laboratory prototype. It is **not** a certified avionics system, flight-control system, or a validated Hardware-in-the-Loop rig. It does not estimate absolute heading because the sensor configuration has no magnetometer.

## Scenario-based problem statement

Aircraft, unmanned aerial vehicles, mobile robots and autonomous platforms need timely information about their orientation. Inertial measurements are affected by accelerometer noise, gyroscope bias and drift, while software scheduling and communication can introduce latency or stale display data.

**Problem:** Develop a QNX-based embedded application that periodically acquires inertial measurements, estimates pitch and roll using sensor fusion, monitors task health and sends timestamped telemetry to a host display. The host must validate incoming records and visibly indicate when telemetry is stale or invalid.

## System architecture

```mermaid
flowchart LR
    IMU[MPU6500<br/>Accelerometer + Gyroscope] -->|I2C| QNX[Raspberry Pi 5<br/>QNX Neutrino 8]
    BARO[BMP280<br/>Temperature + Pressure] -->|I2C| QNX
    QNX --> ACQ[Acquisition + Attitude<br/>100 Hz]
    ACQ --> FUSION[Calibration +<br/>Complementary Filter]
    FUSION --> STATE[Mutex-protected<br/>Latest Sample]
    STATE --> TX[Telemetry Thread<br/>25 Hz TCP]
    SUP[Supervisor<br/>250 ms watchdog] -->|QNX channel / pulses| QNX
    RM[Read-only status node<br/>/dev/eadi_status] --- QNX
    TX -->|CSV over TCP| HOST[Windows Host<br/>Python Receiver]
    HOST --> EADI[Pygame EADI<br/>60 FPS]
    HOST --> CSV[CSV Export]
```

### Processing flow

1. Initialize the QNX application, synchronization objects, I2C device and sensor devices.
2. Configure the MPU6500 and BMP280 and read their identification/calibration registers.
3. Calibrate gyroscope bias while stationary, then capture the level reference.
4. Run the acquisition task at a nominal 100 Hz using absolute `CLOCK_MONOTONIC` deadlines.
5. Scale accelerometer and gyroscope measurements and estimate pitch and roll with a complementary filter. Accelerometer correction is gated when measured acceleration is sufficiently far from the expected gravity magnitude.
6. Publish the latest sample under a mutex configured for priority inheritance.
7. Send the latest sample to the host at a nominal 25 Hz using TCP.
8. Run a supervisor using a QNX channel, timer pulses and worker heartbeats; expose read-only diagnostics through `/dev/eadi_status`.
9. On the host, parse and validate packets, track sequence/timing information, display the attitude and export accepted records to CSV.
10. Mark the display data invalid when no fresh packet has arrived within the configured timeout; shut down and release resources on request.

## Hardware requirements

| Component | Quantity | Purpose |
|---|---:|---|
| Raspberry Pi 5 | 1 | Embedded processing platform running QNX Neutrino |
| MPU6500 IMU | 1 | Three-axis acceleration and angular-rate measurements |
| BMP280 | 1 | Temperature and atmospheric-pressure measurements |
| Breadboard and jumper wires | As required | Sensor interconnection |
| Host PC | 1 | Runs the dashboard and receives TCP telemetry |
| Suitable power supply, boot media and network connection | As required | Powers and connects the target system |

### I2C wiring

The two sensors share the Raspberry Pi I2C bus used by the application (`/dev/i2c1`). Confirm the actual bus mapping and pin configuration for the installed QNX BSP before powering the circuit.

| Raspberry Pi 5 header | MPU6500 | BMP280 |
|---|---|---|
| Pin 1 — 3.3 V | VCC | VCC |
| Pin 6 — GND | GND | GND |
| Pin 3 — GPIO 2 / SDA | SDA | SDA |
| Pin 5 — GPIO 3 / SCL | SCL | SCL |

Use 3.3 V-compatible sensor breakout boards and a common ground. Do not connect a 5 V logic signal to the I2C pins.

## Software and tools

| Software / tool | Purpose |
|---|---|
| QNX Neutrino 8 RTOS | Embedded real-time operating system |
| QNX Software Development Platform and Momentics IDE | Build, deploy and debug the QNX application |
| QNX `qcc` compiler | Compile the target-side C application for the selected target architecture |
| C and POSIX threads | Sensor acquisition, processing, telemetry and supervision |
| QNX I2C driver and `devctlv()` | Communicate with the MPU6500 and BMP280 |
| TCP sockets | Transfer telemetry to the host |
| Python 3 and `pygame-ce` | Host-side telemetry receiver and graphical EADI |

## QNX concepts used

| Concept | Use in this project |
|---|---|
| Fixed-priority scheduling (`SCHED_FIFO`) | Gives acquisition a higher requested priority than telemetry; the application logs the actual policy and priority returned by the OS. |
| POSIX multithreading | Separates acquisition, telemetry, supervisor and status-resource-manager activities. |
| Absolute periodic timing | `clock_nanosleep()` with `CLOCK_MONOTONIC` and `TIMER_ABSTIME` is used for periodic acquisition and telemetry timing. |
| Mutex synchronization | Protects the latest sensor sample and diagnostics shared between threads. |
| Priority inheritance | The sample and diagnostics mutexes are initialized with `PTHREAD_PRIO_INHERIT`. |
| QNX channels and pulses | The supervisor receives timer and worker/shutdown notifications through QNX message-passing primitives. |
| Watchdog / heartbeat supervision | Checks worker heartbeat age and records watchdog faults. |
| Resource manager | Publishes read-only application status at `/dev/eadi_status`. |
| TCP socket communication | Sends timestamped, newline-delimited telemetry records to the host dashboard. |

## Sensor processing

The MPU6500 is configured for the ranges used by the source code: ±2 g accelerometer and ±500 °/s gyroscope. Raw values are scaled using 16384 LSB/g and 65.5 LSB/(°/s), respectively. The application estimates accelerometer pitch and roll and combines those estimates with integrated gyroscope rates using a complementary filter. The filter time constant is configured as 0.50 s, with an accelerometer trust gate of 0.15 g.

The BMP280 is sampled on a slower schedule than the IMU. Its compensated temperature and pressure values are included in the telemetry when valid. Yaw rate is reported from the gyroscope transformation; absolute yaw/heading is not available without a heading reference such as a magnetometer.

## Telemetry and host dashboard

The target sends newline-terminated CSV records over TCP. The current packet contains nine fields:

```text
sequence,monotonic_timestamp_ns,pitch_deg,roll_deg,pitch_rate_deg_s,roll_rate_deg_s,yaw_rate_deg_s,temperature_c,pressure_pa
```

The dashboard listens on TCP port `8080`, validates packet shape and numeric values, tracks accepted/rejected records and sequence gaps, and marks telemetry stale after 0.60 s without a fresh valid packet. The display provides an artificial horizon, pitch ladder, bank pointer, pitch/roll rate tapes, numerical attitude readouts, temperature/pressure readouts, TCP/data status and CSV export.

### Dashboard capture

![QNX EADI dashboard capture](assets/eadi-dashboard.webp)

The image is a supplied runtime capture. Its visible receiver-side values are documented in [recorded observations](docs/validation.md).

## Repository contents

| Path | Description |
|---|---|
| `README.md` | Project description, architecture, setup and execution guide |
| `src/qnx_attitude.c` | QNX Neutrino target-side sensor, attitude, telemetry and supervision application |
| `host/eadi.py` | Python/Pygame TCP receiver and EADI dashboard |
| `assets/eadi-dashboard.webp` | Supplied dashboard runtime screenshot |
| `docs/validation.md` | Recorded console/dashboard observations and pending validation plan |
| `docs/console-observation.txt` | Supplied QNX console output excerpt |

## Build and run

### 1. Configure the target network address

In `Experiment-501/src/qnx_attitude.c`, set `DASH_IP` to the Windows host's reachable IP address. The source currently contains `10.0.0.1` as its configured host address. Ensure the target and host can communicate and that inbound TCP port `8080` is allowed by the host firewall.

### 2. Start the host dashboard

On the Windows host, install Python 3 and run:

```powershell
py -m pip install pygame-ce
py Experiment-501/host/eadi.py
```

The dashboard opens a TCP listener on `0.0.0.0:8080` and waits for the QNX target to connect.

### 3. Build the QNX application

Open the project in QNX Momentics or use the QNX SDP command-line environment configured for the Raspberry Pi 5 target. A representative build command is:

```sh
qcc -Wall -Wextra -O2 -o qnx_attitude Experiment-501/src/qnx_attitude.c -lm -lsocket
```

Select the correct compiler target variant and BSP/toolchain for the installed QNX image. The command above is a starting point; the target variant is installation-specific.

### 4. Run on the QNX target

Ensure the I2C driver exposes the configured device path and that the sensors are connected before running:

```sh
./qnx_attitude
```

Keep the MPU6500 stationary during the initial gyro-bias calibration, then keep the platform level during the accelerometer-reference step. Stop the application with `SIGINT` or `SIGTERM`.

## Recorded output and result

The supplied console excerpt and dashboard capture show the application starting its QNX tasks, connecting the TCP dashboard and reporting runtime diagnostics. The observations are transcribed in [`docs/validation.md`](docs/validation.md). They are observations from the supplied run, not a formal benchmark or accuracy certification.

The project implements a QNX-based inertial attitude-monitoring prototype with periodic acquisition, complementary-filter pitch/roll estimation, TCP telemetry and a host-side EADI. Extended sensor-accuracy, long-duration stability, timing-distribution and fault-injection validation remain pending.

## Limitations and safety

- This is a laboratory prototype, not certified avionics equipment and not suitable for flight-critical use.
- It is an open-loop attitude display; it does not command or control an aircraft or robot.
- No magnetometer is fitted, so absolute yaw/heading is not estimated.
- The supplied observations do not establish sensor accuracy against a calibrated reference.
- Timing observations are limited to the supplied console excerpt; a longer, repeatable measurement campaign is still required.

## Source-of-truth and evidence note

The implementation and packet schema in this experiment are defined by the files in this folder. The QNX target emits the nine-field `CSV-9F` record documented above; the dashboard in `host/eadi.py` must be used with this target version. The separate [QNX-Real-Time-Attitude-System repository](https://github.com/hemashpr/QNX-Real-Time-Attitude-System) is a smaller reference implementation with a different packet schema and is not a drop-in substitute.

The console excerpt and dashboard screenshot are recorded observations, not a substitute for a repeatable validation campaign. Extended accuracy, stability, timing-distribution and fault-injection tests remain pending.
