#include "net_io.h"
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <poll.h>
#include <string.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>

int64_t mcm_now_ms(void) {
    struct timespec now;
    if (clock_gettime(CLOCK_MONOTONIC, &now) < 0) return -1;
    return (int64_t)now.tv_sec * 1000 + now.tv_nsec / 1000000;
}

static mcm_io_result wait_ready(int fd, short events, int64_t deadline) {
    struct pollfd entry = {fd, events, 0};
    for (;;) {
        int64_t now = mcm_now_ms();
        if (now < 0) return MCM_IO_SYSTEM;
        if (now >= deadline) return MCM_IO_TIMEOUT;
        int64_t remaining = deadline - now;
        int timeout = remaining > INT_MAX ? INT_MAX : (int)remaining;
        int result = poll(&entry, 1, timeout);
        if (result > 0) {
            if (entry.revents & POLLNVAL) { errno = EBADF; return MCM_IO_SYSTEM; }
            /* HUP/ERR are consumed by recv/send/getsockopt for the exact error. */
            return MCM_IO_OK;
        }
        if (result < 0 && errno != EINTR) return MCM_IO_SYSTEM;
    }
}

mcm_io_result mcm_socket_prepare(int fd) {
    if (fd < 0) return MCM_IO_ARGUMENT;
    int flags = fcntl(fd, F_GETFL);
    if (flags < 0 || fcntl(fd, F_SETFL, flags | O_NONBLOCK) < 0) return MCM_IO_SYSTEM;
    flags = fcntl(fd, F_GETFD);
    if (flags < 0 || fcntl(fd, F_SETFD, flags | FD_CLOEXEC) < 0) return MCM_IO_SYSTEM;
#ifdef SO_NOSIGPIPE
    int one = 1;
    if (setsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &one, sizeof one) < 0)
        return MCM_IO_SYSTEM;
#endif
    return MCM_IO_OK;
}

mcm_io_result mcm_tcp_connect(const char *ipv4, uint16_t port,
    int timeout_ms, int *out_fd) {
    struct sockaddr_in addr;
    if (ipv4 == NULL || out_fd == NULL || port == 0 || timeout_ms <= 0)
        return MCM_IO_ARGUMENT;
    memset(&addr, 0, sizeof addr);
    addr.sin_family = AF_INET;
    addr.sin_port = htons(port);
    if (inet_pton(AF_INET, ipv4, &addr.sin_addr) != 1) return MCM_IO_ARGUMENT;
    int64_t now = mcm_now_ms();
    if (now < 0) return MCM_IO_SYSTEM;
    int fd = socket(AF_INET, SOCK_STREAM, 0);
    if (fd < 0) return MCM_IO_SYSTEM;
    mcm_io_result result = mcm_socket_prepare(fd);
    if (result != MCM_IO_OK) goto fail;
    if (connect(fd, (struct sockaddr *)&addr, sizeof addr) < 0) {
        if (errno != EINPROGRESS && errno != EINTR) { result = MCM_IO_SYSTEM; goto fail; }
        result = wait_ready(fd, POLLOUT, now + timeout_ms);
        if (result != MCM_IO_OK) goto fail;
        int error = 0;
        socklen_t length = sizeof error;
        if (getsockopt(fd, SOL_SOCKET, SO_ERROR, &error, &length) < 0) {
            result = MCM_IO_SYSTEM; goto fail;
        }
        if (error != 0) { errno = error; result = MCM_IO_SYSTEM; goto fail; }
    }
    *out_fd = fd;
    return MCM_IO_OK;
fail:
    {
        int saved = errno;
        close(fd);
        errno = saved;
    }
    return result;
}

mcm_io_result mcm_send_all(int fd, const uint8_t *bytes, size_t size,
    int64_t deadline_ms, size_t *sent) {
    if (fd < 0 || bytes == NULL || sent == NULL || deadline_ms < 0) return MCM_IO_ARGUMENT;
    *sent = 0;
    while (*sent < size) {
        mcm_io_result result = wait_ready(fd, POLLOUT, deadline_ms);
        if (result != MCM_IO_OK) return result;
        size_t remaining = size - *sent;
        if (remaining > (size_t)SSIZE_MAX) remaining = (size_t)SSIZE_MAX;
        int flags = 0;
#ifdef MSG_NOSIGNAL
        flags = MSG_NOSIGNAL;
#endif
        ssize_t n = send(fd, bytes + *sent, remaining, flags);
        if (n > 0) *sent += (size_t)n;
        else if (n == 0) { errno = EPIPE; return MCM_IO_SYSTEM; }
        else if (errno != EINTR && errno != EAGAIN && errno != EWOULDBLOCK)
            return MCM_IO_SYSTEM;
    }
    return MCM_IO_OK;
}

mcm_io_result mcm_recv_frame(int fd, mcm_frame_reader *reader,
    int64_t deadline_ms, mcm_frame *out) {
    uint8_t bytes[MCM_MAX_FRAME_SIZE];
    if (fd < 0 || reader == NULL || out == NULL || deadline_ms < 0)
        return MCM_IO_ARGUMENT;
    if (reader->failed) return MCM_IO_PROTOCOL;
    for (;;) {
        if (reader->target < MCM_HEADER_SIZE || reader->target > MCM_MAX_FRAME_SIZE ||
            reader->used >= reader->target) return MCM_IO_ARGUMENT;
        mcm_io_result result = wait_ready(fd, POLLIN, deadline_ms);
        if (result != MCM_IO_OK) return result;
        ssize_t n = recv(fd, bytes, reader->target - reader->used, 0);
        if (n == 0) return reader->used == 0 ? MCM_IO_EOF : MCM_IO_TRUNCATED;
        if (n < 0) {
            if (errno == EINTR || errno == EAGAIN || errno == EWOULDBLOCK) continue;
            return MCM_IO_SYSTEM;
        }
        size_t consumed;
        mcm_frame_result frame = mcm_frame_feed(reader, bytes, (size_t)n, &consumed, out);
        if (frame == MCM_FRAME_READY) return MCM_IO_OK;
        if (frame != MCM_FRAME_MORE || consumed != (size_t)n) return MCM_IO_PROTOCOL;
    }
}

const char *mcm_io_message(mcm_io_result result) {
    switch (result) {
    case MCM_IO_OK: return "ok";
    case MCM_IO_ARGUMENT: return "invalid argument";
    case MCM_IO_TIMEOUT: return "timeout";
    case MCM_IO_EOF: return "disconnected";
    case MCM_IO_TRUNCATED: return "truncated frame";
    case MCM_IO_PROTOCOL: return "protocol error";
    default: return "socket error";
    }
}
