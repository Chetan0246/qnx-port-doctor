/*
 * sensor_monitor (Linux version)
 *
 * A tiny periodic "sensor sampler" written the way many Linux daemons are:
 *   - epoll event loop
 *   - timerfd for a 100 ms sampling period
 *   - signalfd for clean shutdown on SIGINT/SIGTERM
 *   - eventfd to let a worker thread wake the loop
 *   - /proc/self/status and /proc/loadavg for health stats
 *   - sched_setaffinity + prctl(PR_SET_NAME)
 *
 * Every one of these is Linux-only. Run `qnx-port-doctor scan` on this
 * directory to see each one mapped to its QNX OS 8.0 equivalent; the
 * hand-ported version is in ../qnx/sensor_monitor_qnx.c.
 *
 * Build/run on Linux:  cc -O2 -Wall -o sensor_monitor sensor_monitor.c -lpthread -lrt
 *                      ./sensor_monitor 20     # 20 ticks of 100 ms, then exit
 */
#define _GNU_SOURCE
#include <errno.h>
#include <pthread.h>
#include <sched.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/epoll.h>
#include <sys/eventfd.h>
#include <sys/prctl.h>
#include <sys/signalfd.h>
#include <sys/timerfd.h>
#include <time.h>
#include <unistd.h>

#define PERIOD_NS   (100 * 1000 * 1000L)  /* 100 ms */
#define STATS_EVERY 10                     /* ticks */

static int g_evfd = -1;

/* Fake sensor: a slow sine-ish ramp so the output looks alive. */
static double read_sensor(unsigned long tick)
{
    return 20.0 + (double)(tick % 50) * 0.1;
}

static long proc_status_kb(const char *key)
{
    char line[256];
    long val = -1;
    FILE *fp = fopen("/proc/self/status", "r");
    if (!fp) return -1;
    while (fgets(line, sizeof line, fp)) {
        if (strncmp(line, key, strlen(key)) == 0) {
            val = strtol(line + strlen(key), NULL, 10);
            break;
        }
    }
    fclose(fp);
    return val;
}

static double loadavg1(void)
{
    double l = -1.0;
    FILE *fp = fopen("/proc/loadavg", "r");
    if (fp) {
        if (fscanf(fp, "%lf", &l) != 1) l = -1.0;
        fclose(fp);
    }
    return l;
}

/* Worker thread: after 1 s, tells the loop "calibration done" via eventfd. */
static void *calibrator(void *arg)
{
    (void)arg;
    usleep(1000 * 1000);
    eventfd_write(g_evfd, 1);
    return NULL;
}

int main(int argc, char **argv)
{
    unsigned long max_ticks = (argc > 1) ? strtoul(argv[1], NULL, 10) : 0; /* 0 = forever */

    /* Pin to CPU 0 and name the thread. */
    cpu_set_t set;
    CPU_ZERO(&set);
    CPU_SET(0, &set);
    if (sched_setaffinity(0, sizeof set, &set) != 0) perror("sched_setaffinity");
    prctl(PR_SET_NAME, "sensor-mon", 0, 0, 0);

    /* Signals -> fd */
    sigset_t mask;
    sigemptyset(&mask);
    sigaddset(&mask, SIGINT);
    sigaddset(&mask, SIGTERM);
    pthread_sigmask(SIG_BLOCK, &mask, NULL);
    int sfd = signalfd(-1, &mask, SFD_CLOEXEC);

    /* Periodic timer -> fd */
    int tfd = timerfd_create(CLOCK_MONOTONIC, TFD_CLOEXEC);
    struct itimerspec its = { .it_interval = { 0, PERIOD_NS }, .it_value = { 0, PERIOD_NS } };
    timerfd_settime(tfd, 0, &its, NULL);

    /* Cross-thread wakeup -> fd */
    g_evfd = eventfd(0, EFD_CLOEXEC);

    int ep = epoll_create1(EPOLL_CLOEXEC);
    struct epoll_event ev = { .events = EPOLLIN };
    ev.data.fd = tfd;   epoll_ctl(ep, EPOLL_CTL_ADD, tfd, &ev);
    ev.data.fd = sfd;   epoll_ctl(ep, EPOLL_CTL_ADD, sfd, &ev);
    ev.data.fd = g_evfd; epoll_ctl(ep, EPOLL_CTL_ADD, g_evfd, &ev);

    pthread_t th;
    pthread_create(&th, NULL, calibrator, NULL);

    printf("sensor_monitor (linux): epoll + timerfd + signalfd + eventfd, period 100 ms\n");
    unsigned long tick = 0;
    int running = 1, calibrated = 0;
    while (running) {
        struct epoll_event events[4];
        int n = epoll_wait(ep, events, 4, -1);
        if (n < 0 && errno == EINTR) continue;
        for (int i = 0; i < n; i++) {
            int fd = events[i].data.fd;
            if (fd == tfd) {
                uint64_t expirations;
                if (read(tfd, &expirations, sizeof expirations) != sizeof expirations) continue;
                tick += expirations;
                printf("tick %3lu  temp=%.1f C%s\n", tick, read_sensor(tick), calibrated ? "" : "  (uncalibrated)");
                if (tick % STATS_EVERY == 0)
                    printf("  [health] VmRSS=%ld kB threads=%ld load1=%.2f\n",
                           proc_status_kb("VmRSS:"), proc_status_kb("Threads:"), loadavg1());
                if (max_ticks && tick >= max_ticks) running = 0;
            } else if (fd == sfd) {
                struct signalfd_siginfo si;
                if (read(sfd, &si, sizeof si) == sizeof si)
                    printf("signal %u received, shutting down\n", si.ssi_signo);
                running = 0;
            } else if (fd == g_evfd) {
                eventfd_t v;
                eventfd_read(g_evfd, &v);
                calibrated = 1;
                printf("  [event] calibration complete\n");
            }
        }
        fflush(stdout);
    }
    pthread_join(th, NULL);
    close(ep); close(tfd); close(sfd); close(g_evfd);
    printf("done after %lu ticks\n", tick);
    return 0;
}
