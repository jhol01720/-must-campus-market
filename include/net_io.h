#ifndef MCM_NET_IO_H
#define MCM_NET_IO_H

#include "frame.h"
#include <stdint.h>

typedef enum {
    MCM_IO_OK = 0,
    MCM_IO_ARGUMENT = -1,
    MCM_IO_SYSTEM = -2,
    MCM_IO_TIMEOUT = -3,
    MCM_IO_EOF = -4,
    MCM_IO_TRUNCATED = -5,
    MCM_IO_PROTOCOL = -6
} mcm_io_result;

/* Monotonic milliseconds; -1 means clock failure. */
int64_t mcm_now_ms(void);
/* Owned stream sockets: nonblocking, close-on-exec, SIGPIPE-safe sending. */
mcm_io_result mcm_socket_prepare(int fd);
/* Numeric IPv4 only, no unbounded DNS lookup. On success caller owns *out_fd;
 * on failure it is unchanged. Port and timeout_ms must be positive. */
mcm_io_result mcm_tcp_connect(const char *ipv4, uint16_t port,
    int timeout_ms, int *out_fd);
/* Client-side operations, not for the server event loop. fd must have been
 * prepared above. One absolute monotonic deadline covers all retries and
 * partial IO. send reports partial progress even on failure. */
mcm_io_result mcm_send_all(int fd, const uint8_t *bytes, size_t size,
    int64_t deadline_ms, size_t *sent);
/* Reader must be initialized. Reads exactly one frame, leaving subsequent
 * frames in the socket. Partial data stays in reader on timeout; out changes
 * only on OK. EOF with a partial frame is TRUNCATED. */
mcm_io_result mcm_recv_frame(int fd, mcm_frame_reader *reader,
    int64_t deadline_ms, mcm_frame *out);
const char *mcm_io_message(mcm_io_result result);

#endif
