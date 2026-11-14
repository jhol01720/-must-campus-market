#include "connection.h"

#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/select.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>

#define SERVER_MAX_CONNECTIONS 128u
#define SERVER_ACCEPT_BUDGET 32u

static volatile sig_atomic_t stopping;

static void stop_server(int signal_number)
{
    (void)signal_number;
    stopping = 1;
}

static uint64_t monotonic_ms(void)
{
    struct timespec value;
    if (clock_gettime(CLOCK_MONOTONIC, &value) < 0) {
        perror("clock_gettime");
        exit(EXIT_FAILURE);
    }
    return (uint64_t)value.tv_sec * 1000u + (uint64_t)value.tv_nsec / 1000000u;
}

static int nonblocking(int fd)
{
    int flags;
    do {
        flags = fcntl(fd, F_GETFL);
    } while (flags < 0 && errno == EINTR);
    if (flags < 0)
        return -1;
    while (fcntl(fd, F_SETFL, flags | O_NONBLOCK) < 0) {
        if (errno != EINTR)
            return -1;
    }
    return 0;
}

static int listen_on(uint16_t port)
{
    int fd = socket(AF_INET, SOCK_STREAM, 0);
    int yes = 1;
    struct sockaddr_in address = {0};
    if (fd < 0)
        return -1;
    address.sin_family = AF_INET;
    address.sin_addr.s_addr = htonl(INADDR_ANY);
    address.sin_port = htons(port);
    if (fd >= FD_SETSIZE || nonblocking(fd) < 0 ||
        setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &yes, sizeof(yes)) < 0 ||
        bind(fd, (struct sockaddr *)&address, sizeof(address)) < 0 ||
        listen(fd, (int)SERVER_MAX_CONNECTIONS) < 0) {
        int saved_errno = fd >= FD_SETSIZE ? EMFILE : errno;
        (void)close(fd);
        errno = saved_errno;
        return -1;
    }
    return fd;
}

static void accept_ready(int listener, connection **clients, uint64_t *retry_at)
{
    unsigned int calls;
    for (calls = 0; calls < SERVER_ACCEPT_BUDGET; ++calls) {
        int fd = accept(listener, NULL, NULL);
        size_t slot;
        if (fd < 0) {
            if (errno == EINTR || errno == ECONNABORTED)
                continue;
            if (errno != EAGAIN && errno != EWOULDBLOCK) {
                perror("accept");
                /* Resource exhaustion must not spin or stall existing clients. */
                *retry_at = monotonic_ms() + 1000;
            }
            return;
        }
        for (slot = 0; slot < SERVER_MAX_CONNECTIONS; ++slot) {
            if (clients[slot] == NULL)
                break;
        }
        if (slot == SERVER_MAX_CONNECTIONS || fd >= FD_SETSIZE ||
            nonblocking(fd) < 0) {
            (void)close(fd);
            continue;
        }
        clients[slot] = connection_create(fd);
        if (clients[slot] == NULL)
            (void)close(fd);
    }
}

static int run_server(int listener)
{
    connection *clients[SERVER_MAX_CONNECTIONS] = {0};
    session_store sessions;
    market_store *market = calloc(1, sizeof(*market));
    uint64_t retry_at = 0;
    int result = EXIT_SUCCESS;
    size_t i;
    if (market == NULL) {
        perror("market store allocation");
        return EXIT_FAILURE;
    }
    session_store_init(&sessions);
    while (!stopping) {
        fd_set readable, writable;
        int highest_fd = listener;
        int ready;
        uint64_t now = monotonic_ms(), wait_ms = 100;
        struct timeval timeout;
        FD_ZERO(&readable);
        FD_ZERO(&writable);
        if (now >= retry_at)
            FD_SET(listener, &readable);
        for (i = 0; i < SERVER_MAX_CONNECTIONS; ++i) {
            connection *conn = clients[i];
            if (conn == NULL)
                continue;
            if (connection_finished(conn, now)) {
                connection_destroy(conn, &sessions);
                clients[i] = NULL;
                continue;
            }
            if (connection_can_read(conn))
                FD_SET(conn->fd, &readable);
            if (conn->tx_used != 0)
                FD_SET(conn->fd, &writable);
            if (conn->fd > highest_fd)
                highest_fd = conn->fd;
            if (conn->draining && conn->drain_deadline_ms - now < wait_ms)
                wait_ms = conn->drain_deadline_ms - now;
        }
        timeout.tv_sec = 0;
        timeout.tv_usec = (suseconds_t)(wait_ms * 1000);
        ready = select(highest_fd + 1, &readable, &writable, NULL, &timeout);
        if (ready < 0) {
            if (errno == EINTR)
                continue; /* Rebuild all sets and timeout. */
            perror("select");
            result = EXIT_FAILURE;
            break;
        }
        now = monotonic_ms();
        /* Service old clients before accepting; never reuse readiness for a new fd. */
        for (i = 0; i < SERVER_MAX_CONNECTIONS; ++i) {
            connection *conn = clients[i];
            int failed = 0;
            if (conn == NULL)
                continue;
            if (connection_finished(conn, now))
                failed = 1;
            if (!failed && FD_ISSET(conn->fd, &writable))
                failed = connection_write(conn) < 0;
            if (!failed && FD_ISSET(conn->fd, &readable))
                failed = connection_read(conn, &sessions, market, now) < 0;
            if (failed || connection_finished(conn, monotonic_ms())) {
                connection_destroy(conn, &sessions);
                clients[i] = NULL;
            }
        }
        if (!stopping && FD_ISSET(listener, &readable))
            accept_ready(listener, clients, &retry_at);
    }
    for (i = 0; i < SERVER_MAX_CONNECTIONS; ++i) {
        if (clients[i] != NULL)
            connection_destroy(clients[i], &sessions);
    }
    free(market);
    return result;
}

int main(int argc, char **argv)
{
    uint16_t port = MCM_TCP_PORT;
    int listener, result;
    struct sigaction action = {0};
    if (argc == 2 && strcmp(argv[1], "--help") == 0) {
        printf("Usage: %s [port:1-65535] (default %u)\n", argv[0], MCM_TCP_PORT);
        return EXIT_SUCCESS;
    }
    if (argc > 2)
        goto bad_arguments;
    if (argc == 2) {
        const char *p;
        char *end;
        unsigned long value;
        if (argv[1][0] == '\0')
            goto bad_arguments;
        for (p = argv[1]; *p != '\0'; ++p) {
            if (*p < '0' || *p > '9')
                goto bad_arguments;
        }
        errno = 0;
        value = strtoul(argv[1], &end, 10);
        if (errno != 0 || *end != '\0' || value == 0 || value > UINT16_MAX)
            goto bad_arguments;
        port = (uint16_t)value;
    }
    sigemptyset(&action.sa_mask);
    action.sa_handler = SIG_IGN;
    if (sigaction(SIGPIPE, &action, NULL) < 0) {
        perror("sigaction");
        return EXIT_FAILURE;
    }
    action.sa_handler = stop_server;
    if (sigaction(SIGINT, &action, NULL) < 0 || sigaction(SIGTERM, &action, NULL) < 0) {
        perror("sigaction");
        return EXIT_FAILURE;
    }
    listener = listen_on(port);
    if (listener < 0) {
        perror("listen");
        return EXIT_FAILURE;
    }
#ifdef MCM_TEST_CODEC
    fputs("TEST ONLY: codec substitute; A integration is NOT verified\n", stderr);
#endif
    printf("MCM server listening on 0.0.0.0:%u\n", (unsigned int)port);
    fflush(stdout);
    result = run_server(listener);
    (void)close(listener);
    return result;

bad_arguments:
    fprintf(stderr, "Usage: %s [port:1-65535]\n", argv[0]);
    return EXIT_FAILURE;
}
