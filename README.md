# qnx-port-doctor

**Find the Linux-only code that blocks a QNX OS 8.0 port, get the QNX equivalent for every line, and generate a working `qcc` build in one command.**

`qnx-port-doctor` is a host tool (Python 3.10+, no dependencies) for the *Developer Tooling & Host Tools* category of the QNX Global Hackathon. It targets **QNX SDP 8.0 / QNX OS 8.0** and is checked against a sample program that is ported by hand and built with `qcc` for **x86_64 and aarch64le QEMU targets**.

```
$ qnx-port-doctor scan examples/sensor_monitor/linux
sensor_monitor.c
  ERROR   sensor_monitor.c:103:15  QPD002 timerfd is Linux-only
          int tfd = timerfd_create(CLOCK_MONOTONIC, TFD_CLOEXEC);
          -> QNX 8.0: Create a POSIX timer that delivers a pulse: ChannelCreate() + ConnectAttach(..., _NTO_SIDE_CHANNEL, 0),
             SIGEV_PULSE_INIT(&ev, coid, prio, code, 0), timer_create(CLOCK_MONOTONIC, &ev, &id), timer_settime(),
             then MsgReceivePulse() in your loop. Timer events do not need MsgRegisterEvent().
             docs: https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/t/timer_create.html
...
3 files scanned (1 source, 2 build) | 25 errors, 2 warnings, 3 info | QNX readiness 54/100
```

## Why

QNX is POSIX, so most code compiles with `qcc` straight away. The parts that don't are the Linux-kernel features that daemons, robotics stacks and automotive middleware lean on: `epoll`, `timerfd`, `eventfd`, `signalfd`, `/proc/self/status`, `/sys/class/...`, `sched_setaffinity`, `prctl`, Linux ioctls, `-lrt`. Today you find them by trial and error, one compiler error at a time, and then look up the QNX way of doing each one: pulses, channels, `ThreadCtl` runmasks, `devctl()` on `/proc/<pid>/ctl`, resource managers, slog2.

`qnx-port-doctor` does that audit up front. It works out the size of the porting job, points to the exact lines, gives you the native QNX replacement with a link to the QNX 8.0 docs, and generates the QNX build files so you can start compiling straight away.

## Features

| | |
|---|---|
| **45 rules, 6 detector kinds** | headers, calls, identifiers/macros, string-literal paths (`/proc`, `/sys`, `/dev`), build-file flags (CMake/Make/Meson/autotools), large stack buffers |
| **QNX 8.0 equivalents with doc links** | every rule names the QNX API (`MsgReceivePulse`, `timer_create`+`SIGEV_PULSE_INIT`, `ThreadCtl(_NTO_TCTL_RUNMASK)`, `ionotify`+`MsgRegisterEvent`, `devctl(DCMD_PROC_INFO)`, `procmgr_ability`, `slog2f`, …) and links the QNX 8.0 page; see [docs/RULES.md](docs/RULES.md) and [docs/VERIFICATION.md](docs/VERIFICATION.md) |
| **Fewer false positives** | a C/C++ lexer skips comments and plain string text, ignores member calls (`obj.clone()`) and same-named declarations, and handles raw strings and digit separators |
| **Knows about `#ifdef`** | code inside `#ifdef __linux__`, `#if !defined(__QNX__)` or the `#else` of `#ifdef __QNX__` is reported as *guarded* (info), and code under `#ifdef __QNX__` is skipped |
| **QNX readiness score** | 0–100, with each (rule, file) pair counted once so one noisy file can't drown out the rest |
| **Reports** | terminal, JSON, Markdown, self-contained HTML, **SARIF 2.1.0** (GitHub code scanning) |
| **Scaffold** | CMake toolchain files for `qcc`/`q++` (`gcc_ntoaarch64le`, `gcc_ntox86_64`), a QNX recursive-make tree (`common.mk`, `nto/aarch64/o.le`, `nto/x86_64/o`), `build-qnx.sh`, `deploy-qemu.sh` for `mkqnximage` VMs, and `PORTING_TODO.md`. Adds `LIBS` your port will need (`fsnotify`, `slog2`) |
| **CI** | `qnx-port-doctor ci` writes a GitHub Actions workflow (SARIF upload + gate), or use the bundled composite action `action.yml` |
| **Suppressions** | `// qnx-port-doctor: ignore` or `ignore=QPD010` on the same or previous line; `--only`, `--disable`, `--exclude`, `--min-severity`, `--hide-guarded` |

## Install

```bash
pip install git+https://github.com/Chetan0246/qnx-port-doctor.git
# or, from a clone:
pip install -e ".[test]" && pytest -q
```

## Usage

```bash
qnx-port-doctor scan path/to/project                      # terminal report, exit 1 if errors
qnx-port-doctor scan . -f html  -o qnx-report.html        # also: json, md, sarif
qnx-port-doctor scan . --fail-on warning --exclude third_party
qnx-port-doctor explain QPD002                            # QNX equivalent + docs for one rule
qnx-port-doctor rules -f md                               # the whole rule table
qnx-port-doctor scaffold . --name myapp --sources src/main.c --scan .   # QNX build files
qnx-port-doctor ci . --path src                           # GitHub Actions workflow
```

Exit codes: `0` = clean (or `--fail-on never`), `1` = findings at or above `--fail-on`, `2` = usage error.

## The demo: Linux daemon → QNX 8.0 on QEMU

`examples/sensor_monitor/` is a small 100 ms periodic sensor sampler:

| File | What it is |
|---|---|
| `linux/sensor_monitor.c` | The original: `epoll` + `timerfd` + `signalfd` + `eventfd`, `/proc/self/status`, `/proc/loadavg`, `sched_setaffinity`, `prctl(PR_SET_NAME)`. Builds and runs on Linux (`make -C examples/sensor_monitor/linux && ./examples/sensor_monitor/linux/sensor_monitor 20`). |
| `qnx/sensor_monitor_qnx.c` | The hand port to QNX 8.0: one channel replaces the epoll set; `timer_create(CLOCK_MONOTONIC)` sends a `SIGEV_PULSE_INIT` pulse every 100 ms; a `sigwaitinfo()` thread and a worker thread wake the loop with `MsgSendPulse()`; `MsgReceivePulse()` is the event loop; `ThreadCtl(_NTO_TCTL_RUNMASK)` pins to CPU 0; `pthread_setname_np()`; `devctl(DCMD_PROC_INFO)` on `/proc/<pid>/ctl` for health stats; CPU count from `_syspage_ptr`; logs to a **slog2** buffer. |
| `qnx-build/` | Generated by `qnx-port-doctor scaffold`: CMake toolchains, the recursive-make tree, build/deploy scripts and `PORTING_TODO.md`. |
| `reports/` | Sample HTML, Markdown, SARIF, JSON and text reports. |

`./demo.sh` runs the whole flow. Steps 1–3 work on any machine. Steps 4–5 need the QNX SDP.

### Step-by-step: get QNX 8.0 running and run the demo yourself

QNX SDP 8.0 needs an **x86_64 Linux or Windows host** (it doesn't support macOS or ARM hosts). Linux is the easiest for the bash scripts below.

1. **Get a free QNX Everywhere license (non-commercial).**
   - Create a myQNX account, or sign in: <https://qnx.software/en/developers/get-started/qnx-everywhere>
   - Fill in the *QNX Everywhere license form* on that page. When the request is approved, the license arrives in your myQNX account.
   - In **myQNX License Manager**, accept the license and deploy it to your own account as a user (QNX SDP 8.0 Quickstart, *Installation*).
2. **Install QNX SDP 8.0.**
   - Download and install the **QNX Software Center** from your myQNX account.
   - In it, add an installation of **QNX Software Development Platform 8.0** (default path `~/qnx800`).
   - Optional: install the **QNX Toolkit for VS Code**.
3. **Set up the environment** in every shell:
   ```bash
   source ~/qnx800/qnxsdp-env.sh      # sets QNX_HOST, QNX_TARGET, PATH, MAKEFLAGS
   qcc -V                              # should list gcc_ntoaarch64le, gcc_ntox86_64, ...
   ```
4. **Create a QEMU target with `mkqnximage`** (ships with SDP 8.0):
   ```bash
   sudo apt install qemu-system-x86 qemu-system-arm     # QEMU on the host
   mkdir -p ~/qnxvm && cd ~/qnxvm
   mkqnximage --type=qemu --arch=x86_64 --ssh-ident=$HOME/.ssh/id_ed25519.pub --clean --build
   mkqnximage --run                                      # or --arch=aarch64le
   # in another shell, once it has booted:
   cd ~/qnxvm && mkqnximage --getip                      # prints the VM's IP
   ssh root@$(mkqnximage --getip)                        # uses your SSH key (or password: root)
   ```
   Images built by `mkqnximage` have the users `root`, `qnxuser` and `user1`–`user6`, and each password is the same as the user name. Stop the VM with `mkqnximage --stop`. If networking doesn't come up, run `mkqnximage --help=brief` and see the QNX Everywhere docs (<https://www.qnx.com/developers/docs/qnxeverywhere/index.html>).
5. **Run the demo:**
   ```bash
   git clone https://github.com/Chetan0246/qnx-port-doctor && cd qnx-port-doctor
   pip install -e .
   QNX_SDP=~/qnx800 QNX_VM_DIR=~/qnxvm ./demo.sh
   ```
   Or by hand:
   ```bash
   qnx-port-doctor scan examples/sensor_monitor/linux                   # 1. scan
   qnx-port-doctor scan examples/sensor_monitor/linux -f html -o r.html # 2. report
   qnx-port-doctor scaffold examples/sensor_monitor --out examples/sensor_monitor/qnx-build \
       --name sensor_monitor_qnx --sources qnx/sensor_monitor_qnx.c \
       --scan examples/sensor_monitor/linux --libs slog2                # 3. scaffold
   mkdir -p out
   qcc -Vgcc_ntox86_64 -Wall -o out/sensor_monitor_qnx.x86_64 \
       examples/sensor_monitor/qnx/sensor_monitor_qnx.c -l slog2        # 4. build (or build-qnx.sh / make)
   scp out/sensor_monitor_qnx.x86_64 root@$(cd ~/qnxvm && mkqnximage --getip):/tmp/sensor_monitor_qnx
   ssh root@<ip> /tmp/sensor_monitor_qnx 20                             # 5. run on QEMU
   ssh root@<ip> slog2info -b sensor_monitor_qnx | tail                 #    see the slog2 buffer
   ssh root@<ip> pidin -p sensor_monitor_qnx threads                    #    threads: sensor-mon, sig-forward, calibrator
   ```

   Captured run output from QNX SDP 8.0 and QNX OS 8.0 on QEMU is in [docs/qnx-run-log.txt](docs/qnx-run-log.txt).

**Build environment for the demo:** QNX SDP 8.0 · toolchain `qcc`/`q++` (GCC 12 in SDP 8.0) with targets `gcc_ntox86_64` and `gcc_ntoaarch64le` · target: QNX OS 8.0 on a QEMU VM made by `mkqnximage --type=qemu` (x86_64 or aarch64le).

## How it works

```
src/qnx_port_doctor/
  rules.py     rule database: pattern kinds, severity, QNX 8.0 equivalent, doc URLs, verification level, libs
  scanner.py   C/C++ lexer (comments/strings/raw strings), #if guard tracker, build-file scanner, scoring
  reports.py   text / JSON / Markdown / HTML / SARIF 2.1.0 writers
  scaffold.py  CMake toolchains, QNX recursive make tree, build/deploy scripts, PORTING_TODO.md
  ci.py        GitHub Actions workflow generator
  cli.py       scan | scaffold | ci | rules | explain
```

Every rule records whether its mapping was checked against the QNX 8.0 docs (`docs`) or needs confirming against your SDP headers (`partial`). See [docs/VERIFICATION.md](docs/VERIFICATION.md).

## Limitations

- It matches patterns. It isn't a compiler front end, so macros that expand to Linux calls, and code generated at build time, are invisible to it. Use it to plan the port and `qcc` to confirm it.
- Hitting a rule doesn't always mean you have to change the code. Some rules are `info` (for example `fork()` works on QNX, but spawn is preferred).
- It reports which constructs need porting and names the QNX equivalent. It doesn't rewrite your code automatically.

## License

Apache-2.0, see [LICENSE](LICENSE). QNX is a trademark of BlackBerry Limited. This project is independent and not endorsed by BlackBerry/QNX.
