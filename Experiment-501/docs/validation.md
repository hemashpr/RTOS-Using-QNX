# Experiment-501 — Recorded observations and validation status

The values below are transcribed from the supplied QNX console excerpt and dashboard screenshot. They describe those captures only. The console excerpt and dashboard screenshot may represent different moments; their counters are not one synchronized measurement interval.

## QNX console observations

| Metric | Recorded observation | Limitation |
|---|---:|---|
| Acquisition target | 100 Hz | Configured target period: 10 ms |
| Telemetry target | 25 Hz | Configured target period: 40 ms |
| Acquisition period range | 10.00–10.97 ms | Range shown in the supplied metrics line |
| Wake jitter | 0.97 ms | One reported value, not a statistical distribution |
| Execution time | 1.54–1.96 ms | Range shown in the supplied excerpt |
| Deadline misses | 0 | Counter shown in the supplied excerpt |
| Watchdog | OK | Status shown in the supplied excerpt |
| MPU errors | 0 | Counter shown in the supplied excerpt |
| BMP errors | 0 | Counter shown in the supplied excerpt |
| TCP errors | 0 | Counter shown in the supplied excerpt |
| Scheduling | SCHED_FIFO | Supervisor 233, acquisition 243, telemetry 223; requested and actual values match in the excerpt |
| Synchronization | PTHREAD_PRIO_INHERIT | Console reports priority-inheritance mutex initialization |
| Supervisor | QNX channel/pulse established | Watchdog timer armed for 250 ms |
| Status endpoint | /dev/eadi_status | Console reports the read-only status node active |

The excerpt shows two-stage calibration: approximately 2 seconds stationary for gyroscope bias, followed by approximately 1 second level for the accelerometer reference. The shown telemetry packet counter progresses from 20 to 45 in successive metrics reports.

## Dashboard screenshot observations

| Dashboard field | Visible value |
|---|---:|
| Protocol | CSV-9F |
| Host receive rate | 25.0 Hz |
| Receiver jitter | 4.02 ms |
| Accepted packets (RX) | 826 |
| Rejected packets | 0 |
| Sequence gaps | 0 |
| Temperature | 29.2 °C |
| Pressure | 1012.58 hPa |
| TCP state | CONNECTED |
| Data state | VALID |
| Attitude readout | Pitch +0.0°, roll −0.0° |

These are values visible in the supplied dashboard capture. Receiver jitter is a host-side arrival-interval statistic from the dashboard; it is not the QNX acquisition wake jitter.

## Validation status

**Recorded demonstration observations:** application startup, sensor calibration sequence, task scheduling reports, watchdog/status-node startup, TCP connection, dashboard packet reception and displayed sensor/attitude values.

**Not established by the supplied evidence:** absolute pitch/roll accuracy, repeatability, long-duration drift, worst-case execution time, deadline-miss rate over a defined large sample, timing under CPU/network load, reconnection recovery time and behavior under injected sensor faults.

## Extended validation plan

| Test | Suggested method | Data to record |
|---|---|---|
| Static angle accuracy | Compare level and positive/negative pitch and roll references against a calibrated fixture or inclinometer | Reference angle, measured angle, error, MAE and maximum absolute error |
| Stationary stability | Record at level for at least 60 seconds | Mean, standard deviation, min/max and drift for pitch and roll |
| Acquisition timing | Collect at least 10,000 acquisition cycles under documented conditions | Period, wake-latency and execution-time distributions, maxima and deadline misses |
| Telemetry timing | Record host arrival timestamps over a defined interval | Mean receive rate, interval distribution, jitter definition and sequence-gap counts |
| Network interruption | Disconnect and restore the host link | Time to DATA INVALID, reconnect behavior and time to valid display recovery |
| Sensor fault handling | Disconnect or make one sensor unavailable in a controlled bench test | Error counters, watchdog state, stale-data behavior and recovery |
| Resource-manager check | Read /dev/eadi_status while the application is running | Returned status fields and behavior during shutdown/fault conditions |

Do not populate pending measurements with estimates. Record the test setup, reference instrument, software version, target configuration and raw logs for each future run.
