#include <stdio.h>
#ifdef __linux__
#include <sys/epoll.h>
static int make_loop(void) { return epoll_create1(0); }
#elif defined(__QNX__)
#include <sys/neutrino.h>
static int make_loop(void) { return ChannelCreate(0); }
#endif

#if !defined(__QNX__)
static void pin(void) { cpu_set_t s; CPU_ZERO(&s); }
#endif

#ifdef __QNX__
static void qnx_only(void) { ThreadCtl(_NTO_TCTL_RUNMASK, (void *)1); }
#else
static int linux_timer(void) { return timerfd_create(1, 0); }
#endif

int main(void) {
    int fd = eventfd(0, 0);   /* unguarded: must be an error */
    return fd + make_loop();
}
