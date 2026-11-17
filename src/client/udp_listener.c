/* A owns this file only (plus docs/handoffs/stage3-a-delivery.md).
 * Build: make udp-listener. Contract: docs/stage3-interfaces.md.
 * This buildable starter deliberately does NOT receive or display events.
 * Exit 2 identifies unfinished work; readiness must only follow successful bind.
 */
#include "udp_event.h"
#include <stdio.h>
#include <string.h>

int main(int argc, char **argv) {
    if (argc == 2 && strcmp(argv[1], "--help") == 0) {
        puts("Usage: mcm-udp-listener [--bind IPv4] [--port 1..65535]");
        puts("Defaults: --bind 0.0.0.0 --port 24021");
        return 0;
    }
    /* TODO A1: parse --bind/--port exactly once; reject unknown, repeated,
     * missing/invalid values. Use inet_pton + mcm_udp_parse_port.
     * TODO A2: sigaction(SIGINT/SIGTERM) handler sets volatile sig_atomic_t;
     * socket(AF_INET, SOCK_DGRAM, 0), bind without SO_REUSEADDR/PORT.
     * Use poll with bounded timeout (e.g. 200 ms) for race-free idle exit.
     * Print/flush READY bind=<ip> port=<decimal> only after successful bind.
     * TODO A3: receive a datagram into uint8_t bytes[MCM_UDP_RECV_CAPACITY].
     * recvmsg: reject MSG_TRUNC OR size != MCM_UDP_EVENT_SIZE. The extra byte
     * also catches a valid 100-byte prefix followed by extra bytes.
     * Empty UDP is a bad packet, not EOF. EINTR checks stop flag; EAGAIN waits.
     * TODO A4: mcm_udp_event event = {0};
     * mcm_udp_result r = mcm_udp_decode(bytes, actual_length, &event);
     * On failure stderr: DROP reason=<mcm_udp_result_name(r)>; continue.
     * On success print the exact EVENT line in the contract (PRIu32, integer
     * cents / 100 and % 100), flush stdout. Display duplicates/out-of-order
     * packets in arrival order; no deduplication or TCP/business operations.
     * TODO A5: close fd on every exit; signal exit prints STOP and returns 0.
     * Fatal syscall errors: ERROR <operation>: <reason> to stderr, return 1.
     * Argument errors: ERROR arguments: <reason> to stderr, return 2.
     */
    (void)argc; (void)argv;
    fprintf(stderr, "UNIMPLEMENTED udp listener; complete TODO A1..A5 (wire=%u bytes)\n",
            (unsigned)MCM_UDP_EVENT_SIZE);
    return 2;
}
