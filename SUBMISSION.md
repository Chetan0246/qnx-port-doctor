# QNX Global Hackathon submission: qnx-port-doctor

- **Category:** Developer Tooling & Host Tools
- **Entrant:** Chetan Moorthy (solo)
- **Repository:** https://github.com/Chetan0246/qnx-port-doctor (Apache-2.0)
- **Video:** https://youtu.be/UTbOOHefvio (public, under 3:00)
- **QNX version / target / toolchain:** QNX SDP 8.0 (QNX OS 8.0, `x86pc x86_64`) · QEMU VM created with `mkqnximage --type=qemu --arch=x86_64` (x86_64 built and executed on QEMU; aarch64le also cross-compiled) · `qcc`/`q++` (GCC 12.2.0) with targets `gcc_ntox86_64` and `gcc_ntoaarch64le`
- **New work:** created from scratch during the Submission Period (November 2026).

## Description (200 words)

Porting Linux code to QNX usually stalls on the same Linux-only features: epoll, timerfd, eventfd, signalfd, /proc/self/status, /sys, sched_setaffinity, prctl, Linux ioctls and -lrt link flags. Developers find them one compiler error at a time, then hunt for the QNX way of doing each one.

qnx-port-doctor is a pip-installable, dependency-free host CLI that does this audit up front. It lexes C/C++ sources and build files, skips comments, member calls and code already wrapped in #ifdef __linux__, and reports each Linux-only construct with file:line, severity and its QNX OS 8.0 equivalent: pulses and MsgReceivePulse, timer_create with SIGEV_PULSE_INIT, ThreadCtl runmasks, ionotify with MsgRegisterEvent, devctl(DCMD_PROC_INFO), procmgr_ability, slog2. Every rule links to the QNX 8.0 documentation it was checked against.

It scores QNX readiness from 0 to 100 and writes terminal, HTML, Markdown, JSON or SARIF reports for GitHub code scanning. It also generates a qcc build: CMake toolchain files for aarch64le and x86_64, a QNX recursive-make tree, deploy scripts for mkqnximage QEMU targets, and a CI workflow.

The demo takes a real Linux daemon from scan to report to scaffold, hand-ports it to native QNX pulses and timers, builds it with qcc and runs it on QEMU. Everything is open source under Apache-2.0.

## Evidence of QNX use

**QNX 8.0 program built with qcc and run on QEMU**
- `examples/sensor_monitor/qnx/sensor_monitor_qnx.c`, the hand port of `examples/sensor_monitor/linux/sensor_monitor.c`:
  - `main()`: `ChannelCreate(0)` and `ConnectAttach(0, 0, chid, _NTO_SIDE_CHANNEL, 0)`. The event loop is `MsgReceivePulse()`, switching on `pulse.code`.
  - 100 ms period: `SIGEV_PULSE_INIT()` + `timer_create(CLOCK_MONOTONIC, ...)` + `timer_settime()` (replaces `timerfd`).
  - `signal_thread()`: `sigwaitinfo()` → `MsgSendPulse(..., PULSE_SIGNAL, signo)` (replaces `signalfd`).
  - `calibrator()`: `MsgSendPulse(..., PULSE_CALIBRATED, 1)` (replaces `eventfd`).
  - `ThreadCtl(_NTO_TCTL_RUNMASK, ...)` (replaces `sched_setaffinity`). `pthread_setname_np(0, ...)` (replaces `prctl(PR_SET_NAME)`).
  - `proc_info()`: `devctl(fd, DCMD_PROC_INFO, ...)` on `/proc/<pid>/ctl` → `procfs_info` (replaces `/proc/self/status`). CPU count from `_syspage_ptr`.
  - `setup_slog2()`: `slog2_register()`, `slog2f()`, `slog2c()`; output viewable with `slog2info` on the target.
- QNX build files: `examples/sensor_monitor/qnx-build/cmake/qnx-x86_64.cmake` and `qnx-aarch64le.cmake` (`CMAKE_SYSTEM_NAME QNX`, `qcc`/`q++`, `gcc_ntox86_64[_cxx]` / `gcc_ntoaarch64le[_cxx]`, `CMAKE_SYSROOT $QNX_TARGET`). Also `qnx-build/build/common.mk` (`include $(QCONFIG)`, `LIBS+=slog2`, `include $(MKFILES_ROOT)/qtargets.mk`) and the variant tree `nto/x86_64/o`, `nto/aarch64/o.le`.
- `qnx-build/scripts/deploy-qemu.sh` uses `mkqnximage --getip`, then `scp`/`ssh` to the QEMU target.

**Host tool output that exists only for QNX 8.0**
- `src/qnx_port_doctor/rules.py`: 45 rules, each mapping a Linux construct to its QNX 8.0 API with a link to the 8.0 docs page (e.g. `QPD002` timerfd → `timer_create` + `SIGEV_PULSE_INIT` + `MsgReceivePulse`; `QPD010` affinity → `ThreadCtl(_NTO_TCTL_RUNMASK)`; `QPD005` inotify → libfsnotify + fsevmgr; `QPD030` /proc → `devctl(DCMD_PROC_INFO)`).
- `src/qnx_port_doctor/scaffold.py`: `toolchain_file()`, `common_mk()`, `generate()` write the QNX qcc toolchains and the QNX recursive-make tree. `scanner.py: ScanResult.libs_needed()` adds QNX libraries (`fsnotify`, `slog2`).
- Sample output: `examples/sensor_monitor/reports/linux-report.{txt,html,md,sarif,json}` (25 errors, 2 warnings, 3 info, readiness 54/100), `qnx-port-report.txt` (the port: 0 findings, 100/100), and `docs/qnx-run-log.txt` (full terminal transcript from QNX SDP 8.0 build, CMake/make builds, QEMU run, `pidin`, `slog2info`, and `uname -a`).
- `docs/VERIFICATION.md` lists the QNX 8.0 doc page behind every mapping.

**Build and run** (full steps in README.md): `source ~/qnx800/qnxsdp-env.sh` → `qcc -Vgcc_ntox86_64 -Wall -o out/sensor_monitor_qnx.x86_64 examples/sensor_monitor/qnx/sensor_monitor_qnx.c -l slog2` → `mkqnximage --type=qemu --arch=x86_64 --ssh-ident=$HOME/.ssh/id_ed25519.pub --clean --build && mkqnximage --run` → `scp out/sensor_monitor_qnx.x86_64 root@$(mkqnximage --getip):/tmp/sensor_monitor_qnx` → `ssh root@<ip> /tmp/sensor_monitor_qnx 20`. Or run `./demo.sh`.

## Video script (target 2:45)

| Time | On screen | Voice-over |
|---|---|---|
| 0:00–0:15 | Title card "qnx-port-doctor". Terminal with `linux/sensor_monitor.c` open, `epoll_wait`/`timerfd_create` highlighted | "QNX is POSIX, so most code just compiles. The Linux-only parts don't, things like epoll, timerfd, signalfd, /proc and CPU affinity. Normally you find them one compiler error at a time. This tool finds them all first." |
| 0:15–0:30 | `make -C examples/sensor_monitor/linux && ./sensor_monitor 12` running on Linux | "Here's a real Linux daemon: a 100-millisecond sensor sampler using epoll, timerfd, signalfd, eventfd and /proc. It runs fine on Linux." |
| 0:30–0:55 | `pip install -e .` then `qnx-port-doctor scan examples/sensor_monitor/linux`; scroll to the QPD002 entry and the summary line | "One command. Each finding gives the file and line, a severity, and the QNX 8.0 replacement. timerfd becomes timer_create with a pulse event and MsgReceivePulse, and it links to the exact QNX 8.0 doc page. Readiness: 54 out of 100." |
| 0:55–1:10 | `qnx-port-doctor scan ... -f html -o r.html`, open it in the browser; then the SARIF file in GitHub's Security → Code scanning tab | "The same results as an HTML report, or as SARIF so they show up in GitHub code scanning on every pull request." |
| 1:10–1:20 | Show `tests/fixtures/guarded.c` with its findings marked "guarded" | "It understands your code: comments, member calls and code already inside #ifdef __linux__ don't count against you." |
| 1:20–1:40 | `qnx-port-doctor scaffold ...`, then the tree of `qnx-build/`, and the toolchain file with `gcc_ntoaarch64le` highlighted | "Next it generates the QNX build: CMake toolchains for qcc on aarch64le and x86_64, a QNX recursive-make tree, deploy scripts for QEMU, and a porting to-do list." |
| 1:40–2:00 | Split screen: Linux file vs `qnx/sensor_monitor_qnx.c`, highlighting ChannelCreate, SIGEV_PULSE_INIT, MsgReceivePulse, ThreadCtl, devctl | "Following the report, I ported the daemon to native QNX. One channel replaces the epoll set, a POSIX timer delivers pulses, signals and worker threads wake the loop with MsgSendPulse, and health stats come from devctl on /proc." |
| 2:00–2:15 | `source ~/qnx800/qnxsdp-env.sh`; `qcc -Vgcc_ntox86_64 ...` and the aarch64le build; `file` output; re-scan of the port showing 0 findings, 100/100 | "Build with qcc for both architectures, and the doctor gives the port a clean bill of health." |
| 2:15–2:35 | QEMU window from `mkqnximage --run`; `deploy-qemu.sh` copies the binary; ticks printing on QNX; `pidin -p sensor_monitor_qnx threads` shows the named threads; `slog2info -b sensor_monitor_qnx` shows the log | "And here it is running on QNX OS 8.0 in QEMU: 100-millisecond ticks from timer pulses, named threads in pidin, and logs in slog2." |
| 2:35–2:45 | Closing card: repo URL, "pip install", "Apache-2.0" | "qnx-port-doctor: see the whole port before you start it. Open source, and ready for your CI." |

Recording tips: record at 1080p, put the terminal font at 18pt or larger, and use only royalty-free or no music (the rules ban copyrighted material). Keep the final cut under 3:00.
