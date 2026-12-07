/*
 * sensor_monitor (QNX OS 8.0 port)
 *
 * Same behaviour as ../linux/sensor_monitor.c, rewritten with native QNX
 * primitives. Each Linux construct -> QNX replacement (as suggested by
 * `qnx-port-doctor scan ../linux`):
 *
 *   epoll loop                -> one channel + MsgReceivePulse()          (QPD001)
 *   timerfd (100 ms)          -> timer_create(CLOCK_MONOTONIC) delivering
 *                                a SIGEV_PULSE_INIT pulse                  (QPD002)
 *   eventfd (thread wakeup)   -> MsgSendPulse() to the same channel        (QPD003)
 *   signalfd (SIGINT/SIGTERM) -> sigwaitinfo() thread + MsgSendPulse()     (QPD004)
 *   sched_setaffinity         -> ThreadCtl(_NTO_TCTL_RUNMASK)              (QPD010)
 *   prctl(PR_SET_NAME)        -> pthread_setname_np(0, ...)                (QPD013)
 *   /proc/self/status         -> devctl(DCMD_PROC_INFO) on /proc/<pid>/ctl (QPD030)
 *   /proc/loadavg             -> CPU count from the system page            (QPD030/QPD019)
 *   printf-only logging       -> slog2 buffer (view with `slog2info`)      (QPD048)
 *
 * Build (QNX SDP 8.0, after `source ~/qnx800/qnxsdp-env.sh`):
 *   qcc -Vgcc_ntox86_64    -Wall -o sensor_monitor_qnx sensor_monitor_qnx.c -l slog2
 *   qcc -Vgcc_ntoaarch64le -Wall -o sensor_monitor_qnx sensor_monitor_qnx.c -l slog2
 * Run on the target:  ./sensor_monitor_qnx 20
 */
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <devctl.h>
#include <sys/neutrino.h>
#include <sys/procfs.h>
#include <sys/slog2.h>
#include <sys/syspage.h>

#define PERIOD_NS   (100 * 1000 * 1000L)  /* 100 ms */
#define STATS_EVERY 10                     /* ticks */

/* Pulse codes: user codes start at _PULSE_CODE_MINAVAIL. */
#define PULSE_TICK       (_PULSE_CODE_MINAVAIL + 0)
#define PULSE_SIGNAL     (_PULSE_CODE_MINAVAIL + 1)
#define PULSE_CALIBRATED (_PULSE_CODE_MINAVAIL + 2)

extern char *__progname;

static int g_coid = -1;       /* side-channel connection to our own channel */
static int g_prio = 10;       /* pulse priority = our priority */
static sigset_t g_sigmask;
static slog2_buffer_t g_log;  /* NULL if slog2 registration failed */

static double read_sensor(unsigned long tick)
{
    return 20.0 + (double)(tick % 50) * 0.1;
}

/* QNX replacement for /proc/self/status: ask procnto via devctl() on /proc/<pid>/ctl. */
static int proc_info(procfs_info *info)
{
    char path[64];
    snprintf(path, sizeof path, "/proc/%d/ctl", getpid());
    int fd = open(path, O_RDONLY);
    if (fd == -1) return -1;
    int rc = devctl(fd, DCMD_PROC_INFO, info, sizeof *info, NULL);
    close(fd);
    return (rc == EOK) ? 0 : -1;
}

/* QNX replacement for signalfd: a thread that waits synchronously and forwards a pulse. */
static void *signal_thread(void *arg)
{
    (void)arg;
    pthread_setname_np(0, "sig-forward");
    for (;;) {
        siginfo_t si;
        if (sigwaitinfo(&g_sigmask, &si) > 0) {
            MsgSendPulse(g_coid, g_prio, PULSE_SIGNAL, si.si_signo);
            return NULL;
        }
    }
}

/* QNX replacement for eventfd: the worker wakes the loop with a pulse. */
static void *calibrator(void *arg)
{
    (void)arg;
    pthread_setname_np(0, "calibrator");
    usleep(1000 * 1000);
    MsgSendPulse(g_coid, g_prio, PULSE_CALIBRATED, 1);
    return NULL;
}

static void setup_slog2(void)
{
    slog2_buffer_set_config_t cfg;
    memset(&cfg, 0, sizeof cfg);
    cfg.buffer_set_name = __progname;
    cfg.num_buffers = 1;
    cfg.verbosity_level = SLOG2_INFO;
    cfg.buffer_config[0].buffer_name = "sensor";
    cfg.buffer_config[0].num_pages = 2;
    if (slog2_register(&cfg, &g_log, 0) == -1) {
        fprintf(stderr, "slog2_register failed (is slogger2 running?); logging to stdout only\n");
        g_log = NULL;
    }
}

int main(int argc, char **argv)
{
    unsigned long max_ticks = (argc > 1) ? strtoul(argv[1], NULL, 10) : 0;

    /* Affinity: run only on CPU 0. The runmask must match a cluster the startup program defined. */
    uint64_t runmask = 0x1;
    if (ThreadCtl(_NTO_TCTL_RUNMASK, (void *)(uintptr_t)runmask) == -1)
        fprintf(stderr, "ThreadCtl(_NTO_TCTL_RUNMASK): %s\n", strerror(errno));
    pthread_setname_np(0, "sensor-mon");
    setup_slog2();

    /* Block SIGINT/SIGTERM in every thread; signal_thread receives them synchronously. */
    sigemptyset(&g_sigmask);
    sigaddset(&g_sigmask, SIGINT);
    sigaddset(&g_sigmask, SIGTERM);
    pthread_sigmask(SIG_BLOCK, &g_sigmask, NULL);

    /* One channel replaces the epoll set: every event source delivers a pulse here. */
    int chid = ChannelCreate(0);
    if (chid == -1) { perror("ChannelCreate"); return EXIT_FAILURE; }
    g_coid = ConnectAttach(0, 0, chid, _NTO_SIDE_CHANNEL, 0);
    if (g_coid == -1) { perror("ConnectAttach"); return EXIT_FAILURE; }

    struct sched_param sp;
    if (SchedGet(0, 0, &sp) != -1) g_prio = sp.sched_priority;

    /* Periodic 100 ms timer that sends PULSE_TICK (timer events need no MsgRegisterEvent()). */
    struct sigevent tev;
    SIGEV_PULSE_INIT(&tev, g_coid, g_prio, PULSE_TICK, 0);
    timer_t tid;
    if (timer_create(CLOCK_MONOTONIC, &tev, &tid) == -1) { perror("timer_create"); return EXIT_FAILURE; }
    struct itimerspec its = { .it_value = { 0, PERIOD_NS }, .it_interval = { 0, PERIOD_NS } };
    timer_settime(tid, 0, &its, NULL);

    pthread_t sig_th, cal_th;
    pthread_create(&sig_th, NULL, signal_thread, NULL);
    pthread_create(&cal_th, NULL, calibrator, NULL);

    unsigned ncpu = _syspage_ptr->num_cpu;
    printf("sensor_monitor (QNX 8.0): channel %d, timer pulse every 100 ms, %u CPU(s)\n", chid, ncpu);
    if (g_log) slog2f(g_log, 0, SLOG2_INFO, "sensor_monitor started, chid=%d", chid);

    unsigned long tick = 0;
    int running = 1, calibrated = 0;
    while (running) {
        struct _pulse pulse;
        if (MsgReceivePulse(chid, &pulse, sizeof pulse, NULL) == -1) {
            if (errno == EINTR) continue;
            perror("MsgReceivePulse");
            break;
        }
        switch (pulse.code) {
        case PULSE_TICK:
            tick++;
            printf("tick %3lu  temp=%.1f C%s\n", tick, read_sensor(tick), calibrated ? "" : "  (uncalibrated)");
            if (tick % STATS_EVERY == 0) {
                procfs_info info;
                if (proc_info(&info) == 0) {
                    printf("  [health] threads=%u cpu_time=%llu ms cpus=%u\n", (unsigned)info.num_threads,
                           (unsigned long long)((info.utime + info.stime) / 1000000ULL), ncpu);
                    if (g_log) slog2f(g_log, 0, SLOG2_INFO, "tick=%lu threads=%u", tick, (unsigned)info.num_threads);
                } else {
                    printf("  [health] devctl(DCMD_PROC_INFO) failed: %s\n", strerror(errno));
                }
            }
            if (max_ticks && tick >= max_ticks) running = 0;
            break;
        case PULSE_SIGNAL:
            printf("signal %d received, shutting down\n", pulse.value.sival_int);
            running = 0;
            break;
        case PULSE_CALIBRATED:
            calibrated = 1;
            printf("  [event] calibration complete\n");
            if (g_log) slog2c(g_log, 0, SLOG2_NOTICE, "calibration complete");
            break;
        default:
            break;
        }
        fflush(stdout);
    }

    timer_delete(tid);
    pthread_join(cal_th, NULL);
    pthread_cancel(sig_th);
    ConnectDetach(g_coid);
    ChannelDestroy(chid);
    printf("done after %lu ticks\n", tick);
    if (g_log) slog2f(g_log, 0, SLOG2_INFO, "done after %lu ticks", tick);
    return EXIT_SUCCESS;
}
