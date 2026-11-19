#include "session.h"

#include <string.h>

/* Demo fixtures only. Stable user IDs; no persistence or registration. */
static const struct {
    const char *name;
    const char *password;
    uint32_t user_id;
} accounts[SERVER_ACCOUNT_COUNT] = {
    {"demo_seller", "demo123", 1},
    {"demo_buyer1", "demo123", 2},
    {"demo_buyer2", "demo123", 3}
};

int session_user_exists(uint32_t user_id)
{
    for (size_t i=0; i<SERVER_ACCOUNT_COUNT; ++i)
        if (accounts[i].user_id==user_id) return 1;
    return 0;
}

void session_store_init(session_store *store)
{
    memset(store, 0, sizeof(*store));
    store->last_session_id = 1000; /* First session matches the golden vector. */
}

uint16_t session_login(session_store *store, server_session *session,
                       const mcm_login_request *request)
{
    size_t i;
    if (session->session_id != 0)
        return MCM_STATUS_ALREADY_AUTHENTICATED;
    for (i = 0; i < SERVER_ACCOUNT_COUNT; ++i) {
        if (strcmp(accounts[i].name, request->student_id) == 0 &&
            strcmp(accounts[i].password, request->password) == 0) {
            if (store->online[i] != 0)
                return MCM_STATUS_DUPLICATE_LOGIN;
            if (store->last_session_id == UINT32_MAX)
                return MCM_STATUS_INTERNAL_ERROR;
            session->session_id = ++store->last_session_id;
            session->user_id = accounts[i].user_id;
            store->online[i] = session->session_id;
            return 0;
        }
    }
    return MCM_STATUS_INVALID_CREDENTIALS;
}

void session_release(session_store *store, server_session *session)
{
    size_t i;
    for (i = 0; i < SERVER_ACCOUNT_COUNT; ++i) {
        if (accounts[i].user_id == session->user_id &&
            store->online[i] == session->session_id)
            store->online[i] = 0;
    }
    memset(session, 0, sizeof(*session));
}
