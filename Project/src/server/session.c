#include "session.h"

#include <string.h>
#include <strings.h>

/* Built-in course fixtures retain their original credentials and IDs. */
static const struct {
    const char *name;
    const char *password;
    uint32_t user_id;
} accounts[SERVER_ACCOUNT_COUNT] = {
    {"user1", "test123", 1},
    {"user2", "test123", 2},
    {"user3", "test123", 3}
#ifdef MCM_TEST_CONCURRENCY_ACCOUNTS
    , {"user4", "test123", 4}
    , {"user5", "test123", 5}
    , {"user6", "test123", 6}
    , {"user7", "test123", 7}
    , {"user8", "test123", 8}
    , {"user9", "test123", 9}
    , {"user10", "test123", 10}
    , {"user11", "test123", 11}
    , {"user12", "test123", 12}
    , {"user13", "test123", 13}
    , {"user14", "test123", 14}
    , {"user15", "test123", 15}
    , {"user16", "test123", 16}
    , {"user17", "test123", 17}
    , {"user18", "test123", 18}
    , {"user19", "test123", 19}
    , {"user20", "test123", 20}
    , {"user21", "test123", 21}
#endif
};

int session_name_reserved(const char *name)
{
    for (size_t i=0; i<SERVER_ACCOUNT_COUNT; i++)
        if (strcasecmp(accounts[i].name,name)==0) return 1;
    return 0;
}

uint16_t session_claim_campus(session_store *store, server_session *session, uint32_t id)
{
    if (session->session_id) return MCM_STATUS_ALREADY_AUTHENTICATED;
    if (!id || id>MCM_USER_MAX) return MCM_STATUS_INVALID_CREDENTIALS;
    if (store->last_session_id==UINT32_MAX) return MCM_STATUS_INTERNAL_ERROR;
    session->session_id=++store->last_session_id;
    session->user_id=id;
    return 0;
}

uint16_t session_claim(session_store *store, server_session *session, uint32_t id)
{
    if (session->session_id) return MCM_STATUS_ALREADY_AUTHENTICATED;
    if (!id || id>MCM_USER_MAX) return MCM_STATUS_INVALID_CREDENTIALS;
    if (store->online[id-1]) return MCM_STATUS_DUPLICATE_LOGIN;
    uint16_t status=session_claim_campus(store,session,id);
    if (!status) store->online[id-1]=session->session_id;
    return status;
}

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
            return session_claim(store,session,accounts[i].user_id);
        }
    }
    return MCM_STATUS_INVALID_CREDENTIALS;
}

void session_release(session_store *store, server_session *session)
{
    uint32_t id=session->user_id;
    if (id && id<=MCM_USER_MAX && store->online[id-1]==session->session_id)
        store->online[id-1]=0;
    memset(session, 0, sizeof(*session));
}
