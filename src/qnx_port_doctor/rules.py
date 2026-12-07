"""Rule database: Linux-only constructs and their QNX OS 8.0 equivalents.

Every mapping below was checked against the QNX SDP 8.0 documentation
(https://www.qnx.com/developers/docs/8.0/) or the QNX Linux Porting Guide
(https://www.qnx.com/developers/docs/qnxeverywhere/com.qnx.doc.qpg/).
`verified` records how sure we are:

* "docs"    - the QNX API/behaviour named in `qnx` is documented for 8.0 and the
              Linux API is absent from the 8.0 C Library Reference index.
* "partial" - the QNX alternative is documented, but some detail (e.g. a field
              name or exact fallback) should be confirmed against your SDP headers.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Tuple

LIB = "https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/"
UTIL = "https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.utilities/topic/"
PROG = "https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.prog/topic/"
QPG = "https://www.qnx.com/developers/docs/qnxeverywhere/com.qnx.doc.qpg/topic/"
IOSOCK = "https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.io_sock/topic/socket_api.html"

SEVERITIES = ("error", "warning", "info")

# Pattern kinds
#   include  - regex matched against the header name in #include <...> / "..."
#   call     - identifier immediately followed by "(" in code (comments/strings removed)
#   ident    - bare identifier token in code
#   string   - regex matched inside C string literals (paths such as /proc/...)
#   build    - regex matched against build files (CMake, Make, Meson, autotools)


@dataclass(frozen=True)
class Rule:
    id: str
    title: str
    severity: str
    category: str
    patterns: Tuple[Tuple[str, str], ...]
    qnx: str
    apis: Tuple[str, ...] = ()
    docs: Tuple[str, ...] = ()
    verified: str = "docs"
    libs: Tuple[str, ...] = ()  # QNX libraries the replacement needs (for scaffold LIBS)
    tags: Tuple[str, ...] = field(default_factory=tuple)

    @property
    def help_uri(self) -> str:
        return self.docs[0] if self.docs else QPG + "porting_Linux_to_QNX.html"


def _ids(*names: str) -> str:
    return r"(?:%s)" % "|".join(names)


RULES: List[Rule] = [
    # ------------------------------------------------------------------ event loops
    Rule(
        "QPD001", "epoll is Linux-only", "error", "event-loop",
        (("include", r"^sys/epoll\.h$"),
         ("call", _ids("epoll_create", "epoll_create1", "epoll_ctl", "epoll_wait", "epoll_pwait", "epoll_pwait2")),
         ("ident", r"EPOLL[A-Z_]*|struct\s+epoll_event")),
        "Use poll()/select() for plain fd multiplexing. To combine fds with QNX native messaging, arm each fd "
        "with ionotify() (the QNX counterpart of epoll), register the sigevent with MsgRegisterEvent(), and "
        "wait for pulses with MsgReceivePulse()/MsgReceive() on a channel.",
        ("poll()", "select()", "ionotify()", "MsgRegisterEvent()", "MsgReceivePulse()"),
        (LIB + "i/ionotify.html", LIB + "p/poll.html", LIB + "m/msgregisterevent.html",
         QPG + "porting_Deep_analysis.html"),
        tags=("portability", "event-loop"),
    ),
    Rule(
        "QPD002", "timerfd is Linux-only", "error", "timers",
        (("include", r"^sys/timerfd\.h$"),
         ("call", _ids("timerfd_create", "timerfd_settime", "timerfd_gettime"))),
        "Create a POSIX timer that delivers a pulse: ChannelCreate() + ConnectAttach(..., _NTO_SIDE_CHANNEL, 0), "
        "SIGEV_PULSE_INIT(&ev, coid, prio, code, 0), timer_create(CLOCK_MONOTONIC, &ev, &id), timer_settime(), "
        "then MsgReceivePulse() in your loop. Timer events do not need MsgRegisterEvent().",
        ("timer_create()", "timer_settime()", "SIGEV_PULSE_INIT()", "ChannelCreate()", "ConnectAttach()",
         "MsgReceivePulse()"),
        (LIB + "t/timer_create.html", LIB + "s/sigevent.html", LIB + "c/channelcreate.html",
         LIB + "m/msgreceivepulse.html", QPG + "sysarch_Create_shim.html"),
        tags=("portability", "real-time"),
    ),
    Rule(
        "QPD003", "eventfd is Linux-only", "error", "event-loop",
        (("include", r"^sys/eventfd\.h$"), ("call", _ids("eventfd", "eventfd_read", "eventfd_write"))),
        "Wake a waiting thread with a pulse instead: MsgSendPulse(coid, prio, code, value) to a channel the "
        "waiter blocks on with MsgReceivePulse(). If the fd must stay pollable, use pipe2() + poll(), or a "
        "shim as the QNX Linux Porting Guide describes.",
        ("MsgSendPulse()", "MsgReceivePulse()", "pipe2()"),
        (LIB + "m/msgsendpulse.html", QPG + "sysarch_Create_shim.html", LIB + "p/pipe2.html"),
        tags=("portability", "ipc"),
    ),
    Rule(
        "QPD004", "signalfd is Linux-only", "error", "signals",
        (("include", r"^sys/signalfd\.h$"), ("call", _ids("signalfd", "signalfd4"))),
        "Block the signals and receive them synchronously in a dedicated thread with sigwaitinfo()/"
        "sigtimedwait(); forward them into your event loop with MsgSendPulse().",
        ("sigwaitinfo()", "sigtimedwait()", "MsgSendPulse()"),
        (LIB + "s/sigwaitinfo.html", QPG + "sysarch_Create_shim.html", LIB + "m/msgsendpulse.html"),
        tags=("portability", "signals"),
    ),
    Rule(
        "QPD005", "inotify works on QNX only with fsevmgr and libfsnotify", "warning", "filesystem",
        (("include", r"^sys/inotify\.h$"),
         ("call", _ids("inotify_init", "inotify_init1", "inotify_add_watch", "inotify_rm_watch"))),
        "QNX 8.0 provides inotify_init()/inotify_add_watch() in libfsnotify (link with -l fsnotify). They open "
        "/dev/fsnotify, so fsevmgr must be running, and only io-blk.so-based and devf-ram filesystems "
        "generate events. inotify_qnx_ext() enables QNX extensions.",
        ("inotify_init()", "inotify_add_watch()", "inotify_qnx_ext()", "fsevmgr"),
        (LIB + "i/inotify_init.html", LIB + "i/inotify_qnx_ext.html"),
        libs=("fsnotify",), tags=("portability", "filesystem"),
    ),
    Rule(
        "QPD006", "fanotify is Linux-only", "error", "filesystem",
        (("include", r"^sys/fanotify\.h$"), ("call", _ids("fanotify_init", "fanotify_mark"))),
        "Use inotify (libfsnotify + fsevmgr) with inotify_qnx_ext(), or have the producer notify consumers "
        "through a resource manager.",
        ("inotify_init()", "inotify_qnx_ext()"),
        (LIB + "i/inotify_init.html",), libs=("fsnotify",), tags=("portability",),
    ),
    Rule(
        "QPD007", "io_uring / libaio are Linux-only", "error", "io",
        (("include", r"^(liburing\.h|linux/io_uring\.h|libaio\.h)$"),
         ("call", _ids("io_uring_queue_init", "io_uring_setup", "io_setup", "io_submit", "io_getevents"))),
        "Use POSIX AIO (aio_read()/aio_write()) or worker threads that block in read()/write() and report "
        "completion with MsgSendPulse().",
        ("aio_read()", "aio_write()", "MsgSendPulse()"),
        (LIB + "a/aio_read.html", LIB + "m/msgsendpulse.html"), tags=("portability",),
    ),
    # ------------------------------------------------------------------ scheduling
    Rule(
        "QPD010", "CPU affinity API is Linux-specific", "error", "scheduling",
        (("call", _ids("sched_setaffinity", "sched_getaffinity", "pthread_setaffinity_np",
                       "pthread_getaffinity_np", "pthread_attr_setaffinity_np")),
         ("ident", _ids("cpu_set_t", "CPU_SET", "CPU_ZERO", "CPU_ISSET", "CPU_CLR"))),
        "QNX uses runmasks: ThreadCtl(_NTO_TCTL_RUNMASK, (void *)runmask) for the calling thread, "
        "_NTO_TCTL_RUNMASK_GET_AND_SET_INHERIT so child threads inherit it, and posix_spawnattr_setrunmask() "
        "for spawned processes. The mask must match a cluster defined by the system/startup program.",
        ("ThreadCtl(_NTO_TCTL_RUNMASK)", "_NTO_TCTL_RUNMASK_GET_AND_SET_INHERIT", "posix_spawnattr_setrunmask()"),
        (LIB + "t/threadctl.html", LIB + "p/posix_spawnattr_setrunmask.html"),
        tags=("portability", "real-time"),
    ),
    Rule(
        "QPD011", "sched_getcpu() is not in the QNX C library", "warning", "scheduling",
        (("call", r"sched_getcpu"),),
        "Use SchedGetCpuNum() to find the CPU the calling thread is running on.",
        ("SchedGetCpuNum()",), (LIB + "s/schedgetcpunum.html",), tags=("portability",),
    ),
    Rule(
        "QPD012", "Linux-only scheduling policy", "error", "scheduling",
        (("ident", _ids("SCHED_IDLE", "SCHED_BATCH", "SCHED_DEADLINE", "SCHED_RESET_ON_FORK")),
         ("call", _ids("sched_setattr", "sched_getattr"))),
        "QNX 8.0 documents SCHED_FIFO, SCHED_RR, SCHED_SPORADIC and SCHED_OTHER for sched_setscheduler(). "
        "Use SCHED_SPORADIC for budgeted (deadline-like) execution.",
        ("sched_setscheduler()", "SCHED_SPORADIC"),
        (LIB + "s/sched_setscheduler.html",), tags=("portability", "real-time"),
    ),
    Rule(
        "QPD013", "prctl() is Linux-only", "error", "process",
        (("include", r"^sys/prctl\.h$"), ("call", r"prctl"),
         ("ident", _ids("PR_SET_NAME", "PR_GET_NAME", "PR_SET_PDEATHSIG", "PR_SET_DUMPABLE", "PR_SET_NO_NEW_PRIVS"))),
        "Thread names: pthread_setname_np(0, name) (max _NTO_THREAD_NAME_MAX). Privileges: procmgr_ability(). "
        "Parent-death notification: procmgr_event_notify() or a channel the child watches.",
        ("pthread_setname_np()", "procmgr_ability()", "procmgr_event_notify()"),
        (LIB + "p/pthread_setname_np.html", LIB + "p/procmgr_ability.html", LIB + "p/procmgr_event_notify.html"),
        tags=("portability",),
    ),
    Rule(
        "QPD014", "Linux capabilities (libcap) do not exist on QNX", "error", "security",
        (("include", r"^(sys/capability\.h|linux/capability\.h)$"),
         ("call", _ids("capset", "capget", "cap_get_proc", "cap_set_proc", "cap_set_flag"))),
        "QNX uses process manager abilities: procmgr_ability() to keep/drop PROCMGR_AID_* abilities; "
        "combine with security policies (secpol) on the target.",
        ("procmgr_ability()",), (LIB + "p/procmgr_ability.html",), tags=("portability", "security"),
    ),
    Rule(
        "QPD015", "Namespaces / clone() are Linux-only", "error", "process",
        (("call", _ids("clone", "clone3", "unshare", "setns", "personality")),),
        "There is no clone()/namespace equivalent. Create processes with posix_spawn()/spawn() and isolate them "
        "with abilities (procmgr_ability()) and security policies.",
        ("posix_spawn()", "spawn()", "procmgr_ability()"),
        (LIB + "p/posix_spawn.html", LIB + "s/spawn.html"), tags=("portability",),
    ),
    Rule(
        "QPD016", "vfork() is not in the QNX C library", "warning", "process",
        (("call", r"vfork"),),
        "Use posix_spawn() (preferred by the QNX Linux Porting Guide) or fork()+exec().",
        ("posix_spawn()",), (LIB + "p/posix_spawn.html", QPG + "porting_Deep_analysis.html"),
        tags=("portability",),
    ),
    Rule(
        "QPD017", "fork(): prefer spawn on QNX", "info", "process",
        (("call", r"fork"),),
        "fork() exists in QNX libc, but the QNX Linux Porting Guide recommends posix_spawn()/spawn(), which "
        "avoids duplicating the address space.",
        ("posix_spawn()", "spawn()"), (LIB + "f/fork.html", QPG + "porting_Deep_analysis.html"),
        tags=("performance",),
    ),
    Rule(
        "QPD018", "Raw Linux syscall numbers", "error", "process",
        (("include", r"^sys/syscall\.h$"), ("call", r"syscall"), ("ident", r"SYS_[a-z_0-9]+|__NR_[a-z_0-9]+")),
        "Linux syscall numbers mean nothing on the QNX microkernel. Call the libc function instead (e.g. "
        "gettid() exists on QNX 8.0) or the QNX kernel call (ThreadCtl(), ChannelCreate(), ...).",
        ("gettid()", "ThreadCtl()"), (LIB + "g/gettid.html", LIB + "t/threadctl.html"), tags=("portability",),
    ),
    Rule(
        "QPD019", "sysinfo()/get_nprocs() are Linux-only", "error", "system-info",
        (("include", r"^sys/sysinfo\.h$"),
         ("call", _ids("sysinfo", "get_nprocs", "get_nprocs_conf", "get_phys_pages", "get_avphys_pages"))),
        "Read system information from the system page: SYSPAGE_ENTRY(cpuinfo), SYSPAGE_ENTRY(asinfo) "
        "(RAM ranges) or _syspage_ptr->num_cpu for the CPU count; inspect a live target with 'pidin info'.",
        ("SYSPAGE_ENTRY()", "_syspage_ptr", "pidin info"),
        (LIB + "s/syspage_entry.html", LIB + "s/_syspage_ptr.html", UTIL + "p/pidin.html"),
        verified="partial", tags=("portability",),
    ),
    Rule(
        "QPD020", "getauxval() is Linux/glibc-only", "warning", "system-info",
        (("include", r"^sys/auxv\.h$"), ("call", r"getauxval")),
        "For CPU feature detection use SYSPAGE_ENTRY(cpuinfo)->flags (e.g. ARM_CPU_FLAG_NEON).",
        ("SYSPAGE_ENTRY(cpuinfo)",), (LIB + "s/syspage_entry.html",), tags=("portability",),
    ),
    # ------------------------------------------------------------------ /proc and /sys
    Rule(
        "QPD030", "Linux /proc file layout", "error", "procfs",
        (("string", r"^/proc/(meminfo|cpuinfo|loadavg|stat|uptime|version|mounts|net(/|$)|sys(/|$)|interrupts|"
                    r"diskstats|partitions|modules|filesystems|swaps|zoneinfo|buddyinfo|pressure)"),
         ("string", r"^/proc/(self|thread-self|%d|%u|%ld|%i|\d+)/(stat|status|statm|maps|smaps|smaps_rollup|fd|"
                    r"fdinfo|task|io|limits|environ|oom_score_adj|oom_adj|cgroup|ns|mountinfo|sched|schedstat|"
                    r"wchan|comm|auxv)(/|$)")),
        "QNX's /proc (procnto) has one directory per pid containing as, cmdline, ctl, exefile, mappings, pmap "
        "and vmstat. Query a process with devctl() on /proc/<pid>/ctl, e.g. DCMD_PROC_INFO (procfs_info: "
        "thread count, CPU times) or DCMD_PROC_MAPINFO. QNX notes /proc is meant for debugging/inspection; "
        "on a target use 'pidin'.",
        ("devctl(DCMD_PROC_INFO)", "procfs_info", "/proc/<pid>/ctl", "pidin"),
        (PROG + "process_proc_filesystem.html", PROG + "process_DCMD_PROC_INFO.html", UTIL + "p/pidin.html"),
        tags=("portability", "procfs"),
    ),
    Rule(
        "QPD031", "/proc/self/exe is Linux-specific", "warning", "procfs",
        (("string", r"^/proc/(self|%d|\d+)/exe$"),),
        "QNX exposes the executable path as the text file /proc/<pid>/exefile (read it, don't readlink it).",
        ("/proc/<pid>/exefile",), (PROG + "process_proc_filesystem.html",), tags=("portability", "procfs"),
    ),
    Rule(
        "QPD032", "/proc/self may not exist on QNX", "warning", "procfs",
        (("string", r"^/proc/(self|thread-self)/(cmdline|exefile|as|ctl)$"),),
        "Build the path from getpid(): \"/proc/%d/cmdline\". QNX documents per-pid directories named by "
        "the decimal process ID.",
        ("getpid()", "/proc/<pid>/cmdline"), (PROG + "process_proc_filesystem.html",),
        verified="partial", tags=("portability", "procfs"),
    ),
    Rule(
        "QPD033", "sysfs (/sys) does not exist on QNX", "error", "sysfs",
        (("string", r"^/sys/(class|devices|bus|kernel|fs|block|module|firmware)(/|$)"),),
        "Device state lives in user-space resource managers: open the device path and use devctl() with "
        "its DCMD_* commands. GPIO and SPI have dedicated QNX frameworks; CPU data is in the system page.",
        ("devctl()", "resource managers", "SYSPAGE_ENTRY()"),
        (LIB + "d/devctl.html", QPG + "sysarch_IPC_and_resmgr.html",
         "https://www.qnx.com/developers/docs/8.0/com.qnx.doc.gpio_framework/topic/overview.html"),
        tags=("portability", "drivers"),
    ),
    Rule(
        "QPD034", "Linux device node", "error", "drivers",
        (("string", r"^/dev/(input/|i2c-|spidev|gpiochip|video\d|v4l|uinput|net/tun|watchdog$|kmsg$|rtc\d|"
                    r"mtd\d|hidraw)"),),
        "These nodes come from Linux kernel drivers. On QNX the equivalent is a resource manager (e.g. the "
        "SPI framework or GPIO framework) with its own path and devctl() commands.",
        ("devctl()", "SPI framework", "GPIO framework"),
        (LIB + "d/devctl.html", "https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.spi_framework/topic/about.html",
         "https://www.qnx.com/developers/docs/8.0/com.qnx.doc.gpio_framework/topic/overview.html"),
        tags=("portability", "drivers"),
    ),
    Rule(
        "QPD035", "/dev/mem mapping", "warning", "drivers",
        (("string", r"^/dev/mem$"),),
        "Map device registers with mmap_device_memory() (and mmap_device_io() for x86 port I/O).",
        ("mmap_device_memory()", "mmap_device_io()"),
        (LIB + "m/mmap_device_memory.html", LIB + "m/mmap_device_io.html"), tags=("drivers",),
    ),
    # ------------------------------------------------------------------ headers / kernel UAPI
    Rule(
        "QPD040", "Linux kernel UAPI header", "error", "headers",
        (("include", r"^linux/(?!io_uring\.h|capability\.h).+"), ("include", r"^asm/.+")),
        "<linux/*.h> and <asm/*.h> describe Linux kernel interfaces. Replace with the POSIX/QNX header, or "
        "talk to the matching QNX resource manager with devctl().",
        ("devctl()",), (LIB + "d/devctl.html", QPG + "porting_Deep_analysis.html"), tags=("portability",),
    ),
    Rule(
        "QPD041", "Linux-specific ioctl request", "error", "drivers",
        (("ident", r"(?:EVIOC[A-Z0-9_]+|VIDIOC_[A-Z0-9_]+|SPI_IOC_[A-Z0-9_]+|I2C_RDWR|I2C_SLAVE(?:_FORCE)?|"
                   r"TUNSETIFF|SIOCETHTOOL|GPIO_GET_[A-Z_]+|BLKGETSIZE64|HDIO_[A-Z_]+|WDIOC_[A-Z_]+|"
                   r"RTC_RD_TIME|RTC_SET_TIME|FS_IOC_[A-Z_]+)"),),
        "Linux driver ioctls have no meaning on QNX. Use devctl() with the DCMD_* commands of the QNX "
        "resource manager that owns the device (see the Devctl and Ioctl Commands reference).",
        ("devctl()", "DCMD_*"),
        (LIB + "d/devctl.html", "https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.devctl/topic/about.html"),
        tags=("portability", "drivers"),
    ),
    Rule(
        "QPD042", "x86 port I/O via <sys/io.h>", "error", "drivers",
        (("include", r"^sys/io\.h$"), ("call", _ids("iopl", "ioperm", "inb", "outb", "inw", "outw", "inl", "outl"))),
        "Request I/O privilege with ThreadCtl(_NTO_TCTL_IO, 0), map ports with mmap_device_io(), then use "
        "in8()/out8() (and in16/in32/out16/out32).",
        ("ThreadCtl(_NTO_TCTL_IO)", "mmap_device_io()", "in8()", "out8()"),
        (LIB + "t/threadctl.html", LIB + "m/mmap_device_io.html", LIB + "i/in8.html"), tags=("drivers",),
    ),
    Rule(
        "QPD043", "Zero-copy Linux file APIs", "error", "io",
        (("include", r"^sys/sendfile\.h$"),
         ("call", _ids("sendfile", "splice", "tee", "vmsplice", "copy_file_range", "memfd_create", "mremap",
                       "fallocate", "sync_file_range", "readahead"))),
        "Not in the QNX 8.0 C library. Use read()/write() loops, posix_fallocate(), posix_fadvise(), and "
        "shm_open(SHM_ANON, ...) instead of memfd_create().",
        ("posix_fallocate()", "posix_fadvise()", "shm_open()"),
        (LIB + "s/shm_open.html", LIB + "p/posix_fallocate.html", LIB + "p/posix_fadvise.html"),
        tags=("portability",),
    ),
    Rule(
        "QPD044", "statfs()/<sys/vfs.h> are Linux-flavoured", "warning", "filesystem",
        (("include", r"^sys/(vfs|statfs)\.h$"), ("call", _ids("statfs", "fstatfs"))),
        "Use the POSIX statvfs()/fstatvfs().", ("statvfs()",), (LIB + "s/statvfs.html",), tags=("portability",),
    ),
    Rule(
        "QPD045", "getrandom()/getentropy() not in QNX libc", "warning", "security",
        (("include", r"^sys/random\.h$"), ("call", _ids("getrandom", "getentropy"))),
        "Read from /dev/random, served on QNX by the random service.",
        ("random service (/dev/random)",), (UTIL + "r/random.html",), verified="partial", tags=("portability",),
    ),
    Rule(
        "QPD046", "glibc-only extension", "warning", "libc",
        (("call", _ids("strchrnul", "mempcpy", "memrchr", "qsort_r", "canonicalize_file_name",
                       "get_current_dir_name", "error_at_line", "secure_getenv", "strverscmp",
                       "versionsort", "pthread_tryjoin_np", "explicit_bzero", "getresuid", "setresuid",
                       "getresgid", "setresgid", "euidaccess", "malloc_trim", "mallinfo2", "backtrace",
                       "backtrace_symbols", "gnu_get_libc_version", "open_memstream", "fmemopen", "ppoll_time64",
                       "pthread_yield", "sigisemptyset", "strlcpy")),
         ("include", r"^(execinfo\.h|gnu/libc-version\.h|mcheck\.h|error\.h)$"),
         ("ident", r"program_invocation_(?:short_)?name")),
        "Not listed in the QNX 8.0 C Library Reference. Provide a portable fallback (e.g. realpath(), "
        "getcwd(), memset_s/volatile memset, sched_yield(), strlcat()-style helpers) behind #ifdef __QNX__. "
        "For crash diagnostics use the QNX dumper utility and core files.",
        ("realpath()", "getcwd()", "sched_yield()", "dumper"),
        (LIB + "r/realpath.html", UTIL + "d/dumper.html"), verified="partial", tags=("portability", "libc"),
    ),
    Rule(
        "QPD047", "systemd / udev integration", "error", "platform",
        (("include", r"^(systemd/.+|libudev\.h)$"),
         ("call", _ids("sd_notify", "sd_journal_print", "sd_journal_send", "udev_new"))),
        "No systemd/udev on QNX. Log with slog2 (slog2_register()/slog2f(), link -l slog2, view with "
        "slog2info) and start services from the image's startup scripts.",
        ("slog2_register()", "slog2f()", "slog2info"),
        (LIB + "s/slog2_register.html", LIB + "s/slog2f.html", UTIL + "s/slog2info.html"),
        libs=("slog2",), tags=("portability", "logging"),
    ),
    Rule(
        "QPD048", "syslog(): consider slog2 on QNX", "info", "logging",
        (("call", _ids("syslog", "openlog")),),
        "syslog() exists on QNX, but the native, low-overhead logger is slog2 (slog2_register()/slog2f()/"
        "slog2c(), link -l slog2); slogger2 collects it and slog2info displays it.",
        ("slog2_register()", "slog2f()", "slogger2", "slog2info"),
        (LIB + "s/slog2f.html", LIB + "s/slog2_register.html", UTIL + "s/slogger2.html"),
        libs=("slog2",), tags=("logging",),
    ),
    Rule(
        "QPD049", "Linux-only flag or clock", "warning", "flags",
        (("ident", _ids("MAP_POPULATE", "MAP_HUGETLB", "MAP_LOCKED", "MAP_NORESERVE", "O_TMPFILE", "O_NOATIME",
                        "O_PATH", "SO_BINDTODEVICE", "TCP_QUICKACK", "TCP_CORK", "CLOCK_BOOTTIME",
                        "CLOCK_MONOTONIC_RAW", "CLOCK_MONOTONIC_COARSE", "CLOCK_REALTIME_COARSE",
                        "CLOCK_TAI", "MADV_DONTDUMP", "MADV_HUGEPAGE")),),
        "Linux-specific constant. QNX 8.0 timers document CLOCK_REALTIME, CLOCK_SOFTTIME, CLOCK_MONOTONIC and "
        "CPU-time clocks; use mlock()/mlockall() instead of MAP_LOCKED and posix_madvise() for advice.",
        ("CLOCK_MONOTONIC", "mlockall()", "posix_madvise()"),
        (LIB + "t/timer_create.html", LIB + "m/mlockall.html", LIB + "p/posix_madvise.html"),
        tags=("portability",),
    ),
    Rule(
        "QPD050", "madvise(): use posix_madvise()", "warning", "memory",
        (("call", r"madvise"),),
        "QNX 8.0 documents posix_madvise(), not madvise().", ("posix_madvise()",),
        (LIB + "p/posix_madvise.html",), tags=("portability",),
    ),
    Rule(
        "QPD051", "Netlink sockets are Linux-only", "error", "network",
        (("ident", _ids("AF_NETLINK", "PF_NETLINK", "NETLINK_ROUTE", "NETLINK_KOBJECT_UEVENT")),),
        "QNX networking (io-sock) is FreeBSD-derived: use getifaddrs(), if_nameindex() and sysctl-style "
        "queries instead of rtnetlink.",
        ("getifaddrs()", "if_nameindex()", "sysctlbyname()"), (IOSOCK,), tags=("portability", "network"),
    ),
    Rule(
        "QPD052", "Large stack buffer", "warning", "memory",
        (("stackbuf", r"65536"),),
        "qcc produces binaries with a much smaller default stack than Linux's 8 MB. Move large buffers to "
        "the heap/static storage, or link with -Wl,-z,stack-size,<bytes> (QNX Linux Porting Guide).",
        ("-Wl,-z,stack-size",), (QPG + "sysarch_Issues.html",), tags=("memory",),
    ),
    Rule(
        "QPD053", "Opening directories needs O_DIRECTORY on QNX", "info", "filesystem",
        (("call", _ids("fdopendir")),),
        "The QNX Linux Porting Guide notes you must pass O_DIRECTORY when opening a file descriptor that "
        "refers to a directory (open(path, O_RDONLY | O_DIRECTORY)).",
        ("open(O_DIRECTORY)",), (QPG + "sysarch_Issues.html", LIB + "o/open.html"), tags=("portability",),
    ),
    Rule(
        "QPD054", "Linux-only platform check", "info", "build",
        (("ident", r"__linux__|__gnu_linux__|__GLIBC__"),),
        "Make sure every #if __linux__/__GLIBC__ branch has a matching __QNX__ branch "
        "(define _QNX_SOURCE to expose QNX APIs).",
        ("__QNX__", "_QNX_SOURCE"), (QPG + "porting_Deep_analysis.html",), tags=("build",),
    ),
    # ------------------------------------------------------------------ build files
    Rule(
        "QPD060", "-lrt is unnecessary on QNX", "warning", "build",
        (("build", r"(?<![\w-])-lrt\b|\brt\b(?=[^\n]*target_link_libraries)|target_link_libraries\([^)]*\brt\b"),),
        "timer_create(), clock_gettime(), shm_open() and mq_open() are in QNX libc, which qcc links "
        "automatically. Remove -lrt for the QNX build (guard with if(NOT QNX)).",
        ("libc",), (LIB + "t/timer_create.html", LIB + "s/shm_open.html"), tags=("build",),
    ),
    Rule(
        "QPD061", "-ldl is unnecessary on QNX", "warning", "build",
        (("build", r"(?<![\w-])-ldl\b|\$\{CMAKE_DL_LIBS\}|target_link_libraries\([^)]*\bdl\b"),),
        "dlopen()/dlsym() are in QNX libc. Drop -ldl for QNX builds.",
        ("dlopen()",), (LIB + "d/dlopen.html",), tags=("build",),
    ),
    Rule(
        "QPD062", "-lpthread is folded into libc on QNX", "info", "build",
        (("build", r"(?<![\w-])-lpthread\b|target_link_libraries\([^)]*\bpthread\b"),),
        "pthread_create() lives in QNX libc; -lpthread is harmless to remove for QNX builds.",
        ("libc",), (LIB + "p/pthread_create.html",), tags=("build",),
    ),
    Rule(
        "QPD063", "Linux-only library dependency", "error", "build",
        (("build", r"(?<![\w-])-l(systemd|cap|numa|aio|uring|udev|bsd|seccomp|selinux)\b|"
                   r"pkg_check_modules\([^)]*(libsystemd|libudev|liburing|libcap)\b"),),
        "These libraries wrap Linux kernel features. See the matching source findings for the QNX "
        "replacement (slog2, procmgr_ability(), runmasks, AIO, ...).",
        ("slog2", "procmgr_ability()", "ThreadCtl()"), (QPG + "porting_Deep_analysis.html",), tags=("build",),
    ),
    Rule(
        "QPD064", "-fsplit-stack is not supported by qcc", "error", "build",
        (("build", r"-fsplit-stack\b"),),
        "The QNX Linux Porting Guide notes applications relying on -fsplit-stack may not compile with qcc. "
        "Set a fixed stack with -Wl,-z,stack-size instead.",
        ("-Wl,-z,stack-size",), (QPG + "sysarch_Issues.html",), tags=("build",),
    ),
    Rule(
        "QPD065", "Build only branches on Linux", "info", "build",
        (("build", r"CMAKE_SYSTEM_NAME\s+(STREQUAL|MATCHES)\s+\"?Linux|if\s*\(\s*(UNIX\s+AND\s+NOT\s+APPLE|LINUX)\b|"
                   r"host_machine\.system\(\)\s*==\s*'linux'"),),
        "Add a QNX branch: CMake sets CMAKE_SYSTEM_NAME to QNX (and the QNX variable) when you use a "
        "QNX toolchain file. Generate one with 'qnx-port-doctor scaffold'.",
        ("CMAKE_SYSTEM_NAME QNX",), ("https://cmake.org/cmake/help/latest/manual/cmake-toolchains.7.html",),
        tags=("build",),
    ),
]

RULES_BY_ID = {r.id: r for r in RULES}


def get_rule(rule_id: str) -> Rule:
    return RULES_BY_ID[rule_id.upper()]
