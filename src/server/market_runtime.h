#ifndef MCM_MARKET_RUNTIME_H
#define MCM_MARKET_RUNTIME_H
#include "market_store.h"
#include "udp_event.h"
#include <netinet/in.h>
typedef struct market_runtime {
    const char *snapshot_path;
    int udp_fd; /* -1 when disabled */
    struct sockaddr_in udp_target;
} market_runtime;
int market_udp_open(market_runtime *runtime, const char *host, uint16_t port, int broadcast);
/* Called after reserving the complete response queue capacity. On error outputs
 * are unchanged except save_failed. Event.type=0 means no new notification. */
uint16_t market_execute(market_store *store, uint32_t user, const mcm_header *header,
                        const uint8_t *payload, uint8_t *response, size_t capacity,
                        size_t *size, int *save_failed, mcm_udp_event *event);
/* Best effort, one nonblocking attempt, only after commit and response enqueue. */
void market_notify(const market_store *store, const mcm_udp_event *event);
#endif
