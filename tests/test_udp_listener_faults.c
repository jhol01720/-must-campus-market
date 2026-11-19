/* B integration checks: load libc declarations before substituting call sites,
 * including fortified headers. Production never includes these replacements. */
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>

static const char *scenario;
static int sig_calls, sockets, closes, receives, polls, nonblock;
static void (*handler)(int);
static int is(const char *s) { return !strcmp(scenario,s); }
static int test_sigaction(int sig, const struct sigaction *action, struct sigaction *old) {
    (void)sig; (void)old; ++sig_calls;
    if ((is("sigaction1") && sig_calls==1) || (is("sigaction2") && sig_calls==2)) {errno=EIO;return -1;}
    handler=action->sa_handler; return 0;
}
static int test_socket(int domain, int type, int protocol) {
    assert(domain==AF_INET && type==SOCK_DGRAM && protocol==0); ++sockets;
    if (is("socket")) {errno=EMFILE;return -1;} return 42;
}
static int test_bind(int fd, const struct sockaddr *addr, socklen_t size) {
    assert(fd==42 && addr && size); return 0;
}
static int test_fcntl(int fd, int cmd, ...) {
    assert(fd==42);
    if (cmd==F_GETFL) { if (is("getfl")) {errno=EIO;return -1;} return 0; }
    assert(cmd==F_SETFL);
    if (is("setfl")) {errno=EIO;return -1;}
    /* The implementation must supply O_NONBLOCK; inspect varargs below. */
    return 0;
}
static int test_poll(struct pollfd *fds, nfds_t count, int timeout) {
    assert(count==1 && timeout>0 && timeout<=1000 && fds->fd==42); ++polls;
    assert(polls<4);
    if (is("poll")) {errno=EIO;return -1;}
    if (is("nval")) {fds->revents=POLLNVAL;return 1;}
    if (is("pollerr")) {fds->revents=POLLERR;return 1;}
    if (is("hup")) {fds->revents=POLLHUP;return 1;}
    if (is("signal_gap") || polls==2 || is("idle")) handler(SIGTERM);
    fds->revents=POLLIN;
    return is("idle")?0:1;
}
static ssize_t test_recvmsg(int fd, struct msghdr *msg, int flags) {
    assert(fd==42 && msg && flags==0); ++receives;
    assert(receives<3);
    if (is("recv")) errno=EIO;
    else if (is("eintr")) errno=EINTR;
    else errno=EAGAIN;
    return -1;
}
static int test_close(int fd) {assert(fd==42);++closes;return 0;}
#define main listener_main
#define sigaction test_sigaction
#define socket test_socket
#define bind test_bind
#define fcntl capture_fcntl
#define poll test_poll
#define recvmsg test_recvmsg
#define close test_close
#include <stdarg.h>
int capture_fcntl(int fd,int cmd,...) {
    if (cmd==F_SETFL) {va_list ap;va_start(ap,cmd);int flags=va_arg(ap,int);va_end(ap);nonblock=(flags&O_NONBLOCK)!=0;}
    return test_fcntl(fd,cmd);
}
/* A macro must not rename the sigaction struct tag. Use a function-like macro. */
#undef sigaction
#define sigaction(...) test_sigaction(__VA_ARGS__)
#include "../src/client/udp_listener.c"
#undef main
#undef sigaction
#undef socket
#undef bind
#undef fcntl
#undef poll
#undef recvmsg
#undef close

int main(int argc,char **argv) {
    assert(argc==2);scenario=argv[1];
    char *args[]={"listener","--bind","127.0.0.1","--port","24021",NULL};
    int success=is("spurious") || is("signal_gap") || is("idle") || is("eintr");
    int result=listener_main(5,args);
    assert(result==(success?0:1));
    assert(closes==(sockets && !is("socket")?1:0));
    if (is("sigaction1") || is("sigaction2")) assert(!sockets);
    if (is("nval") || is("pollerr") || is("hup") || is("signal_gap")) assert(!receives);
    if (is("spurious")) assert(nonblock && receives==1);
    printf("PASS listener fault %s\n",scenario);
    return 0;
}
