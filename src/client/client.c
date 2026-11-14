#include "market.h"
#include "net_io.h"
#include <errno.h>
#include <inttypes.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <termios.h>
#include <unistd.h>

static volatile sig_atomic_t interrupted;
static void on_signal(int signal_number) { (void)signal_number; interrupted = 1; }

enum { LINE_END = 0, LINE_OK = 1, LINE_LONG = 2, LINE_ERROR = -1,
       LINE_DISCONNECTED = -2, LINE_UNEXPECTED = -3 };

/* Unbuffered stdin permits polling both the terminal and the connection.
 * Oversized/NUL-containing lines are drained, never silently truncated. */
static int read_line(int fd, char *out, size_t capacity, int secret) {
    struct termios saved;
    int hidden = 0, result = LINE_ERROR, invalid = 0, pending_cr = 0;
    size_t used = 0;
    if (secret && isatty(STDIN_FILENO)) {
        if (tcgetattr(STDIN_FILENO, &saved) < 0) return LINE_ERROR;
        struct termios quiet = saved;
        quiet.c_lflag &= (tcflag_t)~ECHO;
        if (tcsetattr(STDIN_FILENO, TCSANOW, &quiet) < 0) return LINE_ERROR;
        hidden = 1;
    }
    while (!interrupted) {
        struct pollfd descriptors[2] = {{STDIN_FILENO, POLLIN, 0}, {fd, POLLIN, 0}};
        int ready = poll(descriptors, 2, -1);
        if (ready < 0) { if (errno == EINTR) continue; break; }
        if (descriptors[1].revents) {
            uint8_t byte;
            ssize_t n = recv(fd, &byte, 1, MSG_PEEK);
            if (n == 0) { result = LINE_DISCONNECTED; break; }
            if (n > 0) { result = LINE_UNEXPECTED; break; }
            if (errno != EAGAIN && errno != EWOULDBLOCK && errno != EINTR) break;
        }
        if (descriptors[0].revents & POLLNVAL) break;
        if (!(descriptors[0].revents & (POLLIN | POLLHUP | POLLERR))) continue;
        int c = getchar();
        if (c == EOF) {
            if (ferror(stdin)) break;
            /* Unterminated input at EOF does not execute a partial command. */
            result = LINE_END; break;
        }
        if (c == '\n') {
            out[used] = '\0';
            result = invalid ? LINE_LONG : LINE_OK;
            break;
        }
        /* Accept CRLF even at the field length limit; an embedded CR is
         * preserved so the codec rejects it rather than silently stripping it. */
        if (pending_cr) {
            if (used + 1 >= capacity) invalid = 1;
            else out[used++] = '\r';
            pending_cr = 0;
        }
        if (c == '\r') { pending_cr = 1; continue; }
        if (c == 0 || used + 1 >= capacity) invalid = 1;
        else out[used++] = (char)c;
    }
    if (hidden) {
        if (tcsetattr(STDIN_FILENO, TCSANOW, &saved) < 0) result = LINE_ERROR;
        putchar('\n');
    }
    return result;
}

static int input_failure(int result) {
    if (result == LINE_END || interrupted) return 0;
    if (result == LINE_DISCONNECTED) fprintf(stderr, "ERROR disconnected\n");
    else if (result == LINE_UNEXPECTED) fprintf(stderr, "ERROR unexpected response\n");
    else fprintf(stderr, "ERROR input failure\n");
    return 1;
}

static int number(const char *text, unsigned limit, unsigned *out) {
    unsigned value = 0;
    if (*text == '\0') return 0;
    for (; *text; text++) {
        if (*text < '0' || *text > '9') return 0;
        unsigned digit = (unsigned)(*text - '0');
        if (value > (limit - digit) / 10) return 0;
        value = value * 10 + digit;
    }
    if (value == 0 || value > limit) return 0;
    *out = value;
    return 1;
}

static void help(void) {
    puts("Commands: login, status, help, quit");
    puts("login prompts for student_id and password; password is hidden on a terminal");
}

/* One request deadline covers sending and receiving, including all fragments. */
static mcm_io_result login_exchange(int fd, mcm_frame_reader *reader,
    const mcm_login_request *request, uint32_t id, int timeout_ms,
    mcm_frame *response) {
    uint8_t wire[MCM_HEADER_SIZE + MCM_LOGIN_REQUEST_SIZE];
    mcm_header header = {MCM_PROTOCOL_MAGIC, MCM_PROTOCOL_VERSION, MCM_MSG_LOGIN,
                        MCM_FLAGS_REQUEST, id, MCM_LOGIN_REQUEST_SIZE};
    if (mcm_encode_header(&header, wire, MCM_HEADER_SIZE) != MCM_CODEC_OK ||
        mcm_encode_login_request(request, wire + MCM_HEADER_SIZE,
                                 MCM_LOGIN_REQUEST_SIZE) != MCM_CODEC_OK)
        return MCM_IO_ARGUMENT;
    int64_t now = mcm_now_ms();
    if (now < 0) return MCM_IO_SYSTEM;
    size_t sent;
    mcm_io_result result = mcm_send_all(fd, wire, sizeof wire, now + timeout_ms, &sent);
    memset(wire, 0, sizeof wire);
    if (result != MCM_IO_OK) return result;
    return mcm_recv_frame(fd, reader, now + timeout_ms, response);
}

int main(int argc, char **argv) {
    const char *host = argc > 1 ? argv[1] : "127.0.0.1";
    unsigned port = MCM_TCP_PORT, timeout = 3000;
    if (argc == 2 && strcmp(argv[1], "--help") == 0) {
        puts("Usage: mcm-client [IPv4 [port [timeout_ms]]] (defaults: 127.0.0.1 24020 3000)");
        help(); return 0;
    }
    if (argc > 4 || (argc > 2 && !number(argv[2], 65535, &port)) ||
        (argc > 3 && !number(argv[3], 60000, &timeout))) {
        fprintf(stderr, "Usage: mcm-client [IPv4 [port [timeout_ms:1..60000]]]\n");
        return 2;
    }
    setvbuf(stdin, NULL, _IONBF, 0);
    setvbuf(stdout, NULL, _IONBF, 0);
    struct sigaction action;
    memset(&action, 0, sizeof action);
    action.sa_handler = on_signal;
    sigemptyset(&action.sa_mask);
    if (sigaction(SIGINT, &action, NULL) < 0 || sigaction(SIGTERM, &action, NULL) < 0) {
        perror("signal"); return 1;
    }
    int fd;
    mcm_io_result io = mcm_tcp_connect(host, (uint16_t)port, (int)timeout, &fd);
    if (io != MCM_IO_OK) {
        fprintf(stderr, "ERROR connect: %s\n", mcm_io_message(io)); return 1;
    }
    printf("CONNECTED %s:%u\n", host, port);
    help();
    mcm_frame_reader reader;
    mcm_frame_reader_init(&reader);
    mcm_session session = {0, 0};
    uint32_t next_id = 1;
    int exit_code = 0;
    while (!interrupted) {
        char command[32];
        printf("mcm> ");
        int line = read_line(fd, command, sizeof command, 0);
        if (line == LINE_LONG) { puts("INPUT_ERROR command too long"); continue; }
        if (line != LINE_OK) { exit_code = input_failure(line); break; }
        if (strcmp(command, "quit") == 0) break;
        if (strcmp(command, "help") == 0) { help(); continue; }
        if (strcmp(command, "status") == 0) {
            printf("STATUS authenticated=%d session_id=%" PRIu32 " user_id=%" PRIu32 "\n",
                   session.session_id != 0, session.session_id, session.user_id);
            continue;
        }
        if (strcmp(command, "login") != 0) { puts("INPUT_ERROR use login, status, help or quit"); continue; }
        if (next_id == 0) { fprintf(stderr, "ERROR request_id exhausted; reconnect\n"); exit_code = 1; break; }
        mcm_login_request request = {{0}, {0}};
        printf("student_id: ");
        line = read_line(fd, request.student_id, sizeof request.student_id, 0);
        if (line == LINE_LONG) { puts("INPUT_ERROR student_id too long or contains NUL"); continue; }
        if (line != LINE_OK) { exit_code = input_failure(line); break; }
        printf("password: ");
        line = read_line(fd, request.password, sizeof request.password, 1);
        if (line == LINE_LONG) { memset(&request, 0, sizeof request); puts("INPUT_ERROR password too long or contains NUL"); continue; }
        if (line != LINE_OK) { memset(&request, 0, sizeof request); exit_code = input_failure(line); break; }
        mcm_frame response;
        uint32_t id = next_id;
        io = login_exchange(fd, &reader, &request, id, (int)timeout, &response);
        memset(&request, 0, sizeof request);
        if (io == MCM_IO_ARGUMENT) { puts("INPUT_ERROR invalid login fields"); continue; }
        next_id++;
        if (io != MCM_IO_OK) { fprintf(stderr, "ERROR %s\n", mcm_io_message(io)); exit_code = 1; break; }
        mcm_header *header = &response.header;
        if (header->request_id != id) goto protocol_error;
        if (header->message_type == MCM_MSG_LOGIN && header->flags == MCM_FLAGS_SUCCESS) {
            mcm_login_success value;
            if (mcm_decode_login_success(response.payload, header->payload_length, &value) != MCM_CODEC_OK)
                goto protocol_error;
            session.session_id = value.session_id;
            session.user_id = value.user_id;
            printf("LOGIN_OK session_id=%" PRIu32 " user_id=%" PRIu32 " request_id=%" PRIu32 "\n",
                   session.session_id, session.user_id, id);
        } else if (header->message_type == MCM_MSG_ERROR_RESPONSE && header->flags == MCM_FLAGS_FAILURE) {
            mcm_error_response value;
            if (mcm_decode_error_response(response.payload, header->payload_length, &value) != MCM_CODEC_OK ||
                value.original_type != MCM_MSG_LOGIN) goto protocol_error;
            printf("LOGIN_ERROR code=%u message=%s request_id=%" PRIu32 "\n",
                   (unsigned)value.status_code, value.message, id);
            if (value.status_code == MCM_STATUS_REQUEST_ID_CONFLICT ||
                value.status_code == MCM_STATUS_UNSUPPORTED_VERSION ||
                value.status_code == MCM_STATUS_PAYLOAD_TOO_LARGE) { exit_code = 1; break; }
        } else goto protocol_error;
        continue;
protocol_error:
        fprintf(stderr, "ERROR protocol error\n"); exit_code = 1; break;
    }
    close(fd);
    if (!exit_code) puts("BYE");
    return exit_code;
}
