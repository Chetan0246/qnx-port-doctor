// epoll_wait() in a comment must not be reported
/* neither must
   sched_setaffinity(0, 0, 0) inside a block comment */
#include <string>
struct Foo { Foo *clone() const { return nullptr; } };
const char *doc = "call epoll_wait() here";   // string text is not code
const char *path = "/proc/meminfo";             // but Linux /proc paths in strings are
const char *exe = "/proc/self/exe";
const char *qnx = "/proc/1/ctl";                // valid on QNX
auto raw = R"(sysinfo(&x))";
int main() {
    Foo f; f.clone();                            // member call, not clone(2)
    int n = 1'000'000;
    prctl(PR_SET_NAME, "x"); // qnx-port-doctor: ignore
    // qnx-port-doctor: ignore=QPD010
    sched_setaffinity(0, 0, nullptr);
    char big[131072];
    static char ok[1048576];
    return n + big[0] + ok[0];
}
