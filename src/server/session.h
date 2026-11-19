#ifndef MCM_SERVER_SESSION_H
#define MCM_SERVER_SESSION_H

#include "protocol.h"
#include "market.h"

#define SERVER_ACCOUNT_COUNT 3u

typedef mcm_session server_session;

typedef struct {
    uint32_t last_session_id;
    uint32_t online[SERVER_ACCOUNT_COUNT];
} session_store;

int session_user_exists(uint32_t user_id);
void session_store_init(session_store *store);
/* Request must have passed mcm_decode_login_request. Zero means success. */
uint16_t session_login(session_store *store, server_session *session,
                       const mcm_login_request *request);
void session_release(session_store *store, server_session *session);

#endif
