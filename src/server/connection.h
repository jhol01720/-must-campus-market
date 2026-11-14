#ifndef MCM_SERVER_CONNECTION_H
#define MCM_SERVER_CONNECTION_H

#include "session.h"
#include "market_store.h"
#include <stdbool.h>

#define SERVER_RESPONSE_SIZE MCM_MAX_FRAME_SIZE
#define SERVER_TX_CAPACITY 65536u
#define SERVER_IO_BUDGET 64u

typedef struct {
    uint32_t request_id;
    size_t request_size;
    size_t response_size;
    uint8_t request[MCM_MAX_FRAME_SIZE];
    uint8_t response[SERVER_RESPONSE_SIZE];
} request_entry;

typedef struct {
    int fd;
    server_session session;
    uint8_t rx[MCM_MAX_FRAME_SIZE];
    size_t rx_used;
    size_t rx_target;
    mcm_header header;
    uint8_t tx[SERVER_TX_CAPACITY];
    size_t tx_head;
    size_t tx_used;
    request_entry cache[MCM_REQUEST_CACHE_SIZE];
    size_t next_entry;
    uint32_t highest_id;
    bool draining;
    uint64_t drain_deadline_ms;
} connection;

connection *connection_create(int fd);
void connection_destroy(connection *conn, session_store *store);
bool connection_can_read(const connection *conn);
/* -1 means close; 0 means keep. Only call on select readiness. */
int connection_read(connection *conn, session_store *store,
                    market_store *market, uint64_t now_ms);
int connection_write(connection *conn);
bool connection_finished(const connection *conn, uint64_t now_ms);

#endif
