#ifndef MCM_MARKET_RUNTIME_H
#define MCM_MARKET_RUNTIME_H
#include "market_store.h"
#include "udp_event.h"
#include <netinet/in.h>
typedef struct market_runtime {
    const char *snapshot_path;
    int udp_fd; /* -1 when disabled */
    struct sockaddr_in udp_target;
    struct sqlite3 *db;
    /* Campus-only check at the shared direct/batch/wanted item binding point. */
    uint16_t (*verified_media)(struct sqlite3 *,uint32_t owner,const char *ref);
    int owner_lock;
    char move_row_error[40]; /* Synchronous dispatch, cleared for each move publication. */
    uint32_t unread[MCM_USER_MAX+1];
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
