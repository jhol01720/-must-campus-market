#ifndef MCM_SERVER_SESSION_H
#define MCM_SERVER_SESSION_H

#include "protocol.h"
#include "market.h"
#include "../../include/enhanced.h"

/* Only the isolated concurrency test server enables the larger fixture. */
#ifdef MCM_TEST_CONCURRENCY_ACCOUNTS
#define SERVER_ACCOUNT_COUNT 21u
#else
#define SERVER_ACCOUNT_COUNT 3u
#endif

typedef mcm_session server_session;

typedef struct {
    uint32_t last_session_id;
    uint32_t online[MCM_USER_MAX];
} session_store;

int session_name_reserved(const char *name);
uint16_t session_claim(session_store *, server_session *, uint32_t user_id);
uint16_t session_claim_campus(session_store *, server_session *, uint32_t user_id);
int session_user_exists(uint32_t user_id);
void session_store_init(session_store *store);
/* Request must have passed mcm_decode_login_request. Zero means success. */
uint16_t session_login(session_store *store, server_session *session,
                       const mcm_login_request *request);
void session_release(session_store *store, server_session *session);

#endif
