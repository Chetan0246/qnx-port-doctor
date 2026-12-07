# How the QNX 8.0 mappings were verified

All QNX facts in this repository were checked against the official QNX SDP 8.0 documentation on 2026-11-03. Where a detail could not be confirmed from the docs alone, the rule is marked `verified="partial"`, and so is the line below.

## Linux APIs absent from QNX 8.0

The QNX 8.0 *C Library Reference* index (pages `lib-a.html` … `lib-z.html`, 1,543 entries) has **no entry** for: `epoll_*`, `eventfd`, `timerfd_*`, `signalfd`, `prctl`, `sched_setaffinity`, `pthread_setaffinity_np`, `sched_getcpu`, `clone`/`unshare`/`setns`, `memfd_create`, `sendfile`, `splice`, `getauxval`, `syscall`, `sysinfo`, `get_nprocs`, `getrandom`, `getentropy`, `explicit_bzero`, `backtrace`, `vfork`, `madvise`, `mremap`, `fallocate`, `strchrnul`, `mempcpy`, `memrchr`, `qsort_r`.
Some functions share a page with another function (e.g. `posix_spawnp()` is on the `posix_spawn()` page, and `ppoll()` is on `poll()`). Only APIs that the QNX Linux Porting Guide also names as missing (eventfd, signalfd, timerfd, and epoll → poll/select/devctl), or that have a documented QNX replacement, are marked `error`.

Present in QNX 8.0 (so **not** flagged, or flagged only as advice): `inotify_*` (libfsnotify), `pipe2`, `gettid`, `reallocarray`, `mlockall`, `dlopen` (libc), `posix_fadvise`, `posix_fallocate`, `sigwaitinfo`, `sigtimedwait`, `fork` (libc), `posix_spawn`/`posix_spawnp`, `pthread_setname_np`, `mallinfo`, `mallopt`, `malloc_usable_size`, `statvfs`, `syslog`. Socket functions including `accept4()`, `recvmmsg()`, `sendmmsg()` and `getifaddrs()` are provided by io-sock (FreeBSD-derived).

## Mappings and sources

| Claim used by the tool / the QNX port | Source (QNX 8.0 docs) |
|---|---|
| `ionotify()` "corresponds to the Linux epoll() function"; the event must be registered with `MsgRegisterEvent()`; ionotify/select/poll share the IO_NOTIFY message | lib_ref/topic/i/ionotify.html |
| By default only registered events are accepted (`procnto -U` allows unregistered ones temporarily) | lib_ref/topic/s/sigevent.html |
| `timer_create()`: "The event doesn't need to be registered"; official example: `ChannelCreate(0)`, `ConnectAttach(0,0,chid,_NTO_SIDE_CHANNEL,0)`, `SIGEV_PULSE_INIT`, `timer_create(CLOCK_MONOTONIC,...)`, `MsgReceive`; clocks CLOCK_REALTIME/SOFTTIME/MONOTONIC/CPU-time | lib_ref/topic/t/timer_create.html |
| `MsgReceivePulse(int chid, void *pulse, size_t bytes, struct _msg_info *info)`; `MsgSendPulse(int coid, int priority, int code, long value)`; `MsgReceive()` returns `rcvid_t` | lib_ref/topic/m/msgreceivepulse.html, m/msgsendpulse.html, m/msgreceive.html |
| eventfd/signalfd/timerfd have no direct QNX equivalent; use shims or native mechanisms | qnxeverywhere/com.qnx.doc.qpg/topic/sysarch_Create_shim.html |
| epoll → poll()/select()/devctl(); fork/vfork → spawn preferred; define `_QNX_SOURCE` | qpg/topic/porting_Deep_analysis.html |
| `ThreadCtl(_NTO_TCTL_RUNMASK, (void*)runmask)` with a `uint64_t` mask; `_NTO_TCTL_RUNMASK_GET_AND_SET_INHERIT`; mask must match a cluster; `_NTO_TCTL_IO` | lib_ref/topic/t/threadctl.html |
| `posix_spawnattr_setrunmask()`, `SchedGetCpuNum()`, `procmgr_ability()`, `procmgr_event_notify()` exist | lib_ref index |
| `pthread_setname_np(pthread_t tid, const char *newname)`; tid 0 = calling thread; max `_NTO_THREAD_NAME_MAX` | lib_ref/topic/p/pthread_setname_np.html |
| inotify in **libfsnotify** (`-l fsnotify`), needs **fsevmgr**, only io-blk.so-based and devf-ram filesystems | lib_ref/topic/i/inotify_init.html |
| slog2: `slog2_register()`, `slog2f()`, `slog2c()`, library `-l slog2`, buffer-set example | lib_ref/topic/s/slog2_register.html, s/slog2f.html |
| `/proc/<pid>/` contains `as, cmdline, ctl, exefile, mappings, pmap, vmstat`; `devctl()` on `ctl`; /proc is meant for debugging | prog/topic/process_proc_filesystem.html |
| `DCMD_PROC_INFO` → `procfs_info` (see `debug_process_t` in `<sys/debug.h>`) | prog/topic/process_DCMD_PROC_INFO.html |
| `devctl(int, int, void*, size_t, int*)` in `<devctl.h>` | lib_ref/topic/d/devctl.html |
| `sched_setscheduler()` documents SCHED_FIFO, SCHED_RR, SCHED_SPORADIC, SCHED_OTHER (not IDLE/BATCH/DEADLINE) | lib_ref/topic/s/sched_setscheduler.html |
| `dlopen`, `pthread_create`, `clock_gettime`, `shm_open`, `mq_open`, `timer_create`, `fork` are in **libc** (so `-lrt`, `-ldl` and `-lpthread` aren't needed) | each function's "Library:" section |
| `shm_open()` supports `SHM_ANON` | lib_ref/topic/s/shm_open.html |
| qcc smaller default stack; `-Wl,-z,stack-size,<n>`; `-fsplit-stack` unsupported; open directories with `O_DIRECTORY` | qpg/topic/sysarch_Issues.html |
| qcc targets `gcc_ntoaarch64le`, `gcc_ntoaarch64le_cxx`, `gcc_ntox86_64`, `gcc_ntox86_64_cxx`; `qcc -V12.0,gcc_ntoaarch64le` (GCC 12.0) | utilities/topic/q/qcc.html |
| CMake: `CMAKE_SYSTEM_NAME QNX`, `CMAKE_<LANG>_COMPILER_TARGET`, `CMAKE_SYSROOT $ENV{QNX_TARGET}` | cmake.org cmake-toolchains(7) "Cross Compiling for QNX" |
| Recursive make: `common.mk` includes `$(QCONFIG)` and `$(MKFILES_ROOT)/qtargets.mk`; `NAME`, `INSTALLDIR`, `PINFO`, `CCFLAGS`, `LIBS+=`, `EXTRA_SRCVPATH`, `EXCLUDE_OBJS`; `addvariant nto aarch64 o.le` / `nto x86_64 o`; the variant Makefile is `include ../../../common.mk` | prog/topic/make_convent_Single_application.html, make_convent_Library_and_application.html |
| `LIST=OS/CPU/VARIANT` + `QRECURSE` block for non-leaf Makefiles | same format as qnx-ports/build-files (github.com/qnx-ports/build-files) |
| `QNX_HOST=…/host/linux/x86_64`, `QNX_TARGET=…/target/qnx8`, `MAKEFLAGS=-I$QNX_TARGET/usr/include`, or `source ~/qnx800/qnxsdp-env.sh` | qpg/topic/porting_QNX_cross_env.html |
| `mkqnximage --type=qemu --arch=x86_64|aarch64le --run/--getip/--stop`; users root, qnxuser, user1–6 with password = user name; scp/ssh access | utilities/topic/m/mkqnximage.html |
| SDP 8.0 hosts: x86 Windows/Linux; no macOS, no ARM hosts | qnxsdp.quickstart/topic/install_host.html |
| QNX Everywhere license flow: myQNX account → license form → license issued; then QNX Software Center → install SDP 8.0 | qnx.software/en/developers/get-started/qnx-everywhere, quickstart install_host.html |

## Partially verified (confirm against your SDP headers)

- `procfs_info` field names `num_threads`, `utime` and `stime` used in `sensor_monitor_qnx.c`. The docs only point to `debug_process_t` in `<sys/debug.h>`.
- `_syspage_ptr->num_cpu`. The docs describe `_syspage_ptr`/`SYSPAGE_ENTRY()`, but the `num_cpu` member is described in *Building Embedded Systems* and wasn't fetched.
- `/proc/self` on QNX (rule QPD032). The docs only describe per-pid directories.
- `getrandom()` → `/dev/random` via the `random` service (QPD045); `backtrace()` → `dumper` (QPD046).
