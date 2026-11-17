#include "net_io.h"
#include <assert.h>
#include <errno.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <unistd.h>

/* Only net_io.c is compiled with syscall substitutions. Real socketpairs
 * carry the bytes; these wrappers deterministically inject retry conditions. */
static int fault_send, fault_recv, fault_poll, send_calls, recv_calls;
ssize_t test_send(int fd, const void *bytes, size_t size, int flags) {
    if (fault_send) {
        send_calls++;
        if (send_calls == 1) { errno = EINTR; return -1; }
        if (send_calls == 2) { errno = EAGAIN; return -1; }
        if (size > 3) size = 3;
    }
    return send(fd, bytes, size, flags);
}
ssize_t test_recv(int fd, void *bytes, size_t size, int flags) {
    if (fault_recv) {
        recv_calls++;
        if (recv_calls == 1) { errno = EINTR; return -1; }
        if (recv_calls == 2) { errno = EWOULDBLOCK; return -1; }
        if (size > 3) size = 3;
    }
    return recv(fd, bytes, size, flags);
}
int test_poll(struct pollfd *fds, nfds_t count, int timeout) {
    if (fault_poll) { fault_poll = 0; errno = EINTR; return -1; }
    return poll(fds, count, timeout);
}
static void pair(int sockets[2]) {
    assert(socketpair(AF_UNIX, SOCK_STREAM, 0, sockets) == 0);
    assert(mcm_socket_prepare(sockets[0]) == MCM_IO_OK);
    assert(mcm_socket_prepare(sockets[1]) == MCM_IO_OK);
}
static void alarm_handler(int sig) { (void)sig; }

int main(void) {
    int sockets[2]; size_t sent;
    uint8_t wire[24];
    mcm_header header = {MCM_PROTOCOL_MAGIC, 1, MCM_MSG_LOGIN, MCM_FLAGS_SUCCESS, 1, 8};
    mcm_login_success success = {1001, 1};
    assert(mcm_encode_header(&header, wire, 16) == MCM_CODEC_OK);
    assert(mcm_encode_login_success(&success, wire + 16, 8) == MCM_CODEC_OK);
    pair(sockets);
    fault_send = fault_recv = fault_poll = 1;
    assert(mcm_send_all(sockets[0], wire, sizeof wire, mcm_now_ms() + 1000, &sent) == MCM_IO_OK);
    assert(sent == sizeof wire && send_calls > 3);
    /* A passing transfer alone must not hide a bypassed poll fault hook. */
    assert(fault_poll == 0);
    /* A second frame is queued; first receive must not eat it. */
    fault_send = 0;
    assert(mcm_send_all(sockets[0], wire, sizeof wire, mcm_now_ms() + 1000, &sent) == MCM_IO_OK);
    mcm_frame_reader reader; mcm_frame frame;
    mcm_frame_reader_init(&reader);
    assert(mcm_recv_frame(sockets[1], &reader, mcm_now_ms() + 1000, &frame) == MCM_IO_OK);
    assert(recv_calls > 3 && frame.header.request_id == 1);
    fault_recv = 0;
    assert(mcm_recv_frame(sockets[1], &reader, mcm_now_ms() + 1000, &frame) == MCM_IO_OK);
    assert(mcm_recv_frame(sockets[1], &reader, mcm_now_ms() + 20, &frame) == MCM_IO_TIMEOUT);
    close(sockets[0]);
    assert(mcm_recv_frame(sockets[1], &reader, mcm_now_ms() + 100, &frame) == MCM_IO_EOF);
    close(sockets[1]);

    pair(sockets); mcm_frame_reader_init(&reader);
    assert(send(sockets[0], wire, 5, 0) == 5);
    memset(&frame, 0xAA, sizeof frame);
    assert(mcm_recv_frame(sockets[1], &reader, mcm_now_ms() + 20, &frame) == MCM_IO_TIMEOUT);
    assert(reader.used == 5 && frame.payload[0] == 0xAA);
    assert(send(sockets[0], wire + 5, sizeof wire - 5, 0) == (ssize_t)sizeof wire - 5);
    assert(mcm_recv_frame(sockets[1], &reader, mcm_now_ms() + 100, &frame) == MCM_IO_OK);
    assert(send(sockets[0], wire, 5, 0) == 5);
    close(sockets[0]);
    assert(mcm_recv_frame(sockets[1], &reader, mcm_now_ms() + 100, &frame) == MCM_IO_TRUNCATED);
    close(sockets[1]);

    pair(sockets); mcm_frame_reader_init(&reader);
    wire[4] = 2;
    assert(send(sockets[0], wire, sizeof wire, 0) == sizeof wire);
    assert(mcm_recv_frame(sockets[1], &reader, mcm_now_ms() + 100, &frame) == MCM_IO_PROTOCOL);
    close(sockets[0]); close(sockets[1]); wire[4] = 1;

    pair(sockets);
    int small = 1024;
    assert(setsockopt(sockets[0], SOL_SOCKET, SO_SNDBUF, &small, sizeof small) == 0);
    size_t length = 1024 * 1024;
    uint8_t *large = malloc(length); assert(large != NULL); memset(large, 'a', length);
    assert(mcm_send_all(sockets[0], large, length, mcm_now_ms() + 30, &sent) == MCM_IO_TIMEOUT);
    assert(sent > 0 && sent < length); free(large);
    close(sockets[1]);
    assert(mcm_send_all(sockets[0], wire, sizeof wire, mcm_now_ms() + 100, &sent) == MCM_IO_SYSTEM);
    close(sockets[0]); /* SIGPIPE must not terminate the test. */

    /* Repeated signals may not reset an absolute timeout. */
    pair(sockets); mcm_frame_reader_init(&reader);
    struct sigaction action; memset(&action, 0, sizeof action);
    action.sa_handler = alarm_handler; sigemptyset(&action.sa_mask);
    assert(sigaction(SIGALRM, &action, NULL) == 0);
    struct itimerval timer = {{0, 1000}, {0, 1000}};
    assert(setitimer(ITIMER_REAL, &timer, NULL) == 0);
    int64_t start = mcm_now_ms();
    assert(mcm_recv_frame(sockets[1], &reader, start + 30, &frame) == MCM_IO_TIMEOUT);
    memset(&timer, 0, sizeof timer); assert(setitimer(ITIMER_REAL, &timer, NULL) == 0);
    assert(mcm_now_ms() - start < 500);
    close(sockets[0]); close(sockets[1]);
    int fd = 123;
    assert(mcm_tcp_connect("not-an-ip", 24020, 100, &fd) == MCM_IO_ARGUMENT && fd == 123);
    assert(mcm_tcp_connect("127.0.0.1", 0, 100, &fd) == MCM_IO_ARGUMENT && fd == 123);
    assert(mcm_socket_prepare(-1) == MCM_IO_ARGUMENT);
    puts("PASS net_io: short IO, EINTR/EAGAIN, absolute timeout, partial resume, EOF/truncation, SIGPIPE, framing");
    return 0;
}
