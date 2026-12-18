# RTOS Using QNX — Experiment Index

**Course:** 19EC527 — Real Time Operating System using QNX

This repository contains the ten experiment folders listed in the lab index, including the Experiment-501 mini project.

## Experiments

| Experiment | Date in submitted index | Topic | Repository folder |
|---|---:|---|---|
| 101 | 21/10/2026 | Process creation using `fork()` | [Experiment-101](Experiment-101/) |
| 201 | 26/10/2026 | Process creation using `posix_spawn()` | [Experiment-201](Experiment-201/) |
| 202 | 31/10/2026 | Thread synchronization using a mutex | [Experiment-202](Experiment-202/) |
| 301 | 02/11/2026 | Client/server message passing | [Experiment-301](Experiment-301/) |
| 302 | 14/11/2026 | Multiple message request types | [Experiment-302](Experiment-302/) |
| 303 | 16/11/2026 | Name-based server discovery and delayed reply | [Experiment-303](Experiment-303/) |
| 401 | 17/11/2026 | Inter-process communication using shared memory | [Experiment-401](Experiment-401/) |
| 402 | 05/12/2026 | Interrupt Service Thread (IST) | [Experiment-402](Experiment-402/) |
| 403 | 08/12/2026 | High-resolution timer and tolerance | [Experiment-403](Experiment-403/) |
| 501 | 12/12/2026 | QNX Real-Time Attitude System mini project | [Experiment-501](Experiment-501/) |

Dates and titles follow the submitted lab index. A listed folder and README do not, by themselves, prove that an experiment was run or assessed.

## Experiment-501

- [Project README](Experiment-501/README.md)
- [QNX target source](Experiment-501/src/qnx_attitude.c)
- [Host EADI dashboard](Experiment-501/host/eadi.py)
- [Recorded console excerpt](Experiment-501/docs/console-observation.txt)
- [Recorded observations and validation status](Experiment-501/docs/validation.md)

## Repository structure

Each experiment has its own folder and README. Experiment-501 includes source, host dashboard, documentation and a dashboard capture.

## Evidence status

Experiment-501 contains a supplied console excerpt and dashboard capture transcribed into its validation document. Extended accuracy, stability, timing-distribution, load and fault-injection tests remain pending. See the validation document before interpreting the recorded observations as performance claims.

## Lab index document

The printable lab index is available in [Index/RTOS using QNX lab Index.docx](Index/RTOS%20using%20QNX%20lab%20Index.docx).

## Assessment fields

Complete the printed marks, signature, register number and date fields as required by the institution. Do not publish private student identifiers unnecessarily in a public repository.
