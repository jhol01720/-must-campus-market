/* UDP listener originally delivered by A; integration recorded in docs/contributions.md.
 * Build: make udp-listener. Protocol: docs/protocol.md.
 * Independent UDP listener: receive MCU3v1 datagrams and display events.
 * Stage3 A deliverable, S3-B1-20261118.
 */
#ifndef _POSIX_C_SOURCE
#define _POSIX_C_SOURCE 200809L
#endif

#include "udp_event.h"

#include <stdio.h>
#include <string.h>
#include <errno.h>
#include <unistd.h>
#include <signal.h>
#include <inttypes.h>
#include <arpa/inet.h>
#include <sys/types.h>
#include <sys/socket.h>
#include <poll.h>
#include <fcntl.h>

/* A2: the handler only sets the atomic flag. No SA_RESTART, so a signal
 * always interrupts poll()/recvmsg() and the loop can exit promptly. */
static volatile sig_atomic_t g_stop = 0;
static void on_signal(int signo) {
    (void)signo;
    g_stop = 1;
}

static void usage(FILE *fp) {
    fprintf(fp, "Usage: mcm-udp-listener [--bind IPv4] [--port 1..65535]\n");
    fprintf(fp, "Defaults: --bind 0.0.0.0 --port 24021\n");
}

/* A1: --bind / --port at most once each, any order. --help is handled by
 * main() only when it is the sole argument; any other appearance is invalid.
 * Returns 0 on success, -1 on any argument error (caller exits 2). */
static int parse_args(int argc, char **argv, const char **bind_out,
                      uint16_t *port_out) {
    int bind_seen = 0, port_seen = 0;
    const char *bind = NULL;
    uint16_t port = (uint16_t)MCM_UDP_EVENT_PORT;

    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--bind") == 0) {
            if (bind_seen || i + 1 >= argc) return -1;
            const char *v = argv[++i];
            if (v[0] == '\0' || v[0] == '-') return -1;
            bind = v;
            bind_seen = 1;
        } else if (strcmp(argv[i], "--port") == 0) {
            if (port_seen || i + 1 >= argc) return -1;
            const char *v = argv[++i];
            if (v[0] == '\0' || v[0] == '-') return -1;
            if (mcm_udp_parse_port(v, &port) != 0) return -1;
            port_seen = 1;
        } else {
            return -1; /* unknown option, stray value, or misplaced --help */
        }
    }

    *bind_out = bind ? bind : "0.0.0.0";
    *port_out = port;
    return 0;
}

/* A4: exactly one EVENT line per accepted datagram, integer cents formatting,
 * then flush stdout immediately. Arrival order is preserved, no dedup/sort,
 * no TCP or business-state operations. */
static void print_event(const mcm_udp_event *e) {
    const char *tname = mcm_udp_type_name(e->type);
    if (tname == NULL) tname = "UNKNOWN";
    printf("EVENT %s event=%" PRIu32 " item=%" PRIu32 " trade=%" PRIu32
           " seller=%" PRIu32 " buyer=%" PRIu32 " price=%" PRIu32 ".%02" PRIu32
           " title=%s\n",
           tname, e->event_id, e->item_id, e->trade_id,
           e->seller_id, e->buyer_id,
           e->price_cents / 100u, e->price_cents % 100u,
           e->title);
    fflush(stdout);
}

int main(int argc, char **argv) {
    /* --help is valid only as the single argument. */
    if (argc == 2 && strcmp(argv[1], "--help") == 0) {
        usage(stdout);
        return 0;
    }

    const char *bind_str = NULL;
    uint16_t port = 0;
    if (parse_args(argc, argv, &bind_str, &port) != 0) {
        fprintf(stderr, "ERROR arguments: invalid, duplicate, missing or "
                        "out-of-range option/value\n");
        usage(stderr);
        return 2;
    }

    struct in_addr addr;
    memset(&addr, 0, sizeof(addr));
    if (inet_pton(AF_INET, bind_str, &addr) != 1) {
        fprintf(stderr, "ERROR arguments: invalid bind address\n");
        return 2;
    }

    /* A2: install handlers, create an IPv4 UDP socket and bind it.
     * SO_REUSEADDR / SO_REUSEPORT are deliberately NOT set. */
    struct sigaction sa;
    memset(&sa, 0, sizeof(sa));
    sa.sa_handler = on_signal;
    sigemptyset(&sa.sa_mask);
    sa.sa_flags = 0;
    if (sigaction(SIGINT, &sa, NULL) < 0 || sigaction(SIGTERM, &sa, NULL) < 0) {
        fprintf(stderr, "ERROR sigaction: %s\n", strerror(errno));
        return 1;
    }

    int fd = socket(AF_INET, SOCK_DGRAM, 0);
    if (fd < 0) {
        fprintf(stderr, "ERROR socket: %s\n", strerror(errno));
        return 1;
    }

    /* B integration: readiness can be stale/spurious, and a stop signal can
     * arrive between poll and recvmsg. Never enter an unbounded receive. */
    int flags = fcntl(fd, F_GETFL);
    if (flags < 0 || fcntl(fd, F_SETFL, flags | O_NONBLOCK) < 0) {
        fprintf(stderr, "ERROR fcntl: %s\n", strerror(errno));
        close(fd);
        return 1;
    }

    struct sockaddr_in srv;
    memset(&srv, 0, sizeof(srv));
    srv.sin_family = AF_INET;
    srv.sin_port = htons(port);
    srv.sin_addr = addr;

    if (bind(fd, (struct sockaddr *)&srv, (socklen_t)sizeof(srv)) < 0) {
        fprintf(stderr, "ERROR bind: %s\n", strerror(errno));
        close(fd);
        return 1;
    }

    printf("READY bind=%s port=%" PRIu16 "\n", bind_str, port);
    fflush(stdout);

    /* A3/A4: bounded poll loop; recvmsg into the 101-byte buffer so that a
     * valid 100-byte prefix followed by extra bytes is detectable. */
    uint8_t bytes[MCM_UDP_RECV_CAPACITY];
    struct pollfd pfd;
    memset(&pfd, 0, sizeof(pfd));
    pfd.fd = fd;
    pfd.events = POLLIN;
    int fatal = 0;

    while (!g_stop) {
        int ready = poll(&pfd, 1, 200);
        if (ready < 0) {
            if (errno == EINTR) continue; /* loop re-checks g_stop */
            fprintf(stderr, "ERROR poll: %s\n", strerror(errno));
            fatal = 1;
            break;
        }
        if (g_stop) break;
        if (pfd.revents & (POLLERR | POLLHUP | POLLNVAL)) {
            fprintf(stderr, "ERROR poll: unexpected socket readiness flags\n");
            fatal = 1;
            break;
        }
        if (ready == 0 || !(pfd.revents & POLLIN)) continue; /* idle timeout, re-check stop flag */

        struct iovec iov;
        memset(&iov, 0, sizeof(iov));
        iov.iov_base = bytes;
        iov.iov_len = sizeof(bytes);

        struct msghdr msg;
        memset(&msg, 0, sizeof(msg));
        msg.msg_iov = &iov;
        msg.msg_iovlen = 1;

        ssize_t n = recvmsg(fd, &msg, 0);
        if (n < 0) {
            if (errno == EINTR) {
                if (g_stop) break;
                continue;
            }
            if (errno == EAGAIN || errno == EWOULDBLOCK) continue;
            fprintf(stderr, "ERROR recvmsg: %s\n", strerror(errno));
            fatal = 1;
            break;
        }

        /* MSG_TRUNC, any length != 100 (including zero-byte UDP, which is a
         * bad packet, not EOF) => DROP LENGTH and keep receiving. */
        if ((msg.msg_flags & MSG_TRUNC) != 0 ||
            n != (ssize_t)MCM_UDP_EVENT_SIZE) {
            fprintf(stderr, "DROP reason=LENGTH\n");
            continue;
        }

        mcm_udp_event event = {0};
        mcm_udp_result r = mcm_udp_decode(bytes, (size_t)n, &event);
        if (r != MCM_UDP_OK) {
            const char *rn = mcm_udp_result_name(r);
            fprintf(stderr, "DROP reason=%s\n", rn ? rn : "UNKNOWN");
            continue;
        }
        print_event(&event);
    }

    /* A5: close on every path; signal exit prints STOP and returns 0. */
    close(fd);
    if (!fatal && g_stop) {
        printf("STOP\n");
        fflush(stdout);
        return 0;
    }
    return 1;
}
