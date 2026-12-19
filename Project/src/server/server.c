#include "campus_incidents.h"
#include "campus_db.h"
#include "connection.h"
#include "market_runtime.h"
#include "snapshot.h"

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

static int listen_on(uint16_t port, const char *host)
{
    int fd = socket(AF_INET, SOCK_STREAM, 0);
    int yes = 1;
    struct sockaddr_in address = {0};
    if (fd < 0)
        return -1;
    address.sin_family = AF_INET;
    if (inet_pton(AF_INET, host, &address.sin_addr) != 1) {
        (void)close(fd);
        errno = EINVAL;
        return -1;
    }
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

static int run_server(int listener, market_store *market)
{
    connection *clients[SERVER_MAX_CONNECTIONS] = {0};
    session_store sessions;
    uint64_t retry_at = 0, next_incident_check = 0;
    int result = EXIT_SUCCESS;
    size_t i;
    session_store_init(&sessions);
    while (!stopping) {
        fd_set readable, writable;
        int highest_fd = listener;
        int ready;
        uint64_t now = monotonic_ms(), wait_ms = 100;
        struct timeval timeout;
        if (market->runtime && market->runtime->db && now >= next_incident_check) {
            /* Deliver a deadline even when clients have closed their browsers. */
            if (campus_incident_tick(market))
                fprintf(stderr, "Could not update incident deadlines; will retry\n");
            next_incident_check = now + 1000;
        }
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
    return result;
}

int main(int argc, char **argv)
{
    uint16_t port = MCM_TCP_PORT;
    int listener, result, no_udp=0, broadcast=0;
    unsigned seen=0;
    const char *host="127.0.0.1";
    const char *tcp_host="0.0.0.0";
    uint16_t udp_port=MCM_UDP_EVENT_PORT;
    market_runtime runtime={.snapshot_path="data/runtime/market.snapshot",.udp_fd=-1,.owner_lock=-1};
    const char *database=NULL;
    market_store *market;
    struct sigaction action = {0};
    if (argc==2 && strcmp(argv[1],"--help")==0) {
        printf("Usage: %s [port:1-65535] [--bind-host IPv4] [--snapshot PATH] [--database PATH] [--udp-host IPv4] [--udp-port PORT] [--udp-broadcast | --no-udp]\nDefaults: TCP 0.0.0.0:24020, snapshot data/runtime/market.snapshot, UDP 127.0.0.1:24021\n",argv[0]);
        return EXIT_SUCCESS;
    }
    for (int i=1;i<argc;++i) {
        unsigned bit;
        const char *value=NULL;
        if (!strcmp(argv[i],"--snapshot")) bit=1;
        else if (!strcmp(argv[i],"--database")) bit=128;
        else if (!strcmp(argv[i],"--udp-host")) bit=2;
        else if (!strcmp(argv[i],"--udp-port")) bit=4;
        else if (!strcmp(argv[i],"--udp-broadcast")) bit=8;
        else if (!strcmp(argv[i],"--no-udp")) bit=16;
        else if (!strcmp(argv[i],"--bind-host")) bit=64;
        else if (argv[i][0]>='0' && argv[i][0]<='9') bit=32;
        else goto bad_arguments;
        if (seen&bit) goto bad_arguments;
        seen|=bit;
        if (bit<=4 || bit==64 || bit==128) {
            if (++i>=argc || !argv[i][0] || strncmp(argv[i],"--",2)==0) goto bad_arguments;
            value=argv[i];
        }
        if (bit==1) runtime.snapshot_path=value;
        if (bit==128) database=value;
        if (bit==2) { struct in_addr addr; if (inet_pton(AF_INET,value,&addr)!=1) goto bad_arguments; host=value; }
        if (bit==4 && mcm_udp_parse_port(value,&udp_port)<0) goto bad_arguments;
        if (bit==8) broadcast=1;
        if (bit==16) no_udp=1;
        if (bit==32 && mcm_udp_parse_port(argv[i],&port)<0) goto bad_arguments;
        if (bit==64) { struct in_addr addr; if (inet_pton(AF_INET,value,&addr)!=1) goto bad_arguments; tcp_host=value; }
    }
    if (database && !(seen&64)) tcp_host="127.0.0.1";
    if (no_udp && (seen&14)) goto bad_arguments;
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
    market=calloc(1,sizeof *market);
    if (!market) { perror("market allocation"); return EXIT_FAILURE; }
    market->runtime=&runtime;
    listener = listen_on(port,tcp_host);
    if (listener < 0) {
        perror("listen"); free(market); return EXIT_FAILURE;
    }
    if (!no_udp && market_udp_open(&runtime,host,udp_port,broadcast)<0) {
        perror("ERROR UDP setup"); close(listener); free(market); return EXIT_FAILURE;
    }
    if ((database ? campus_open(market,database) : snapshot_load(runtime.snapshot_path,market))<0) {
        fprintf(stderr,"ERROR snapshot load path=%s: %s\n",runtime.snapshot_path,strerror(errno));
        if (runtime.udp_fd>=0) close(runtime.udp_fd);
        close(listener); free(market); return EXIT_FAILURE;
    }
#ifdef MCM_TEST_CODEC
    fputs("TEST ONLY: using the substitute codec\n", stderr);
#endif
    printf("MCM server listening on %s:%u\n", tcp_host, (unsigned int)port);
    fflush(stdout);
    result = run_server(listener,market);
    if (runtime.db) { sqlite3_close(runtime.db); close(runtime.owner_lock); }
    free(market);
    if (runtime.udp_fd>=0) (void)close(runtime.udp_fd);
    (void)close(listener);
    return result;

bad_arguments:
    fprintf(stderr, "ERROR arguments: invalid, duplicate, missing or incompatible option; use %s --help\n", argv[0]);
    return EXIT_FAILURE;
}
