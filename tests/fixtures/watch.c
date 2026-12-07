#include <sys/inotify.h>
#include <linux/input.h>
int main(void) {
    int fd = inotify_init1(0);
    ioctl(fd, EVIOCGRAB, 1);
    return open("/sys/class/gpio/export", 1) + fd;
}
