#include "session.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

int main(void)
{
    session_store store;
    server_session a = {0}, b = {0}, old;
    mcm_login_request request = {"demo_seller", "demo123"};
    session_store_init(&store);
    assert(session_login(&store, &a, &request) == 0);
    assert(a.session_id == 1001 && a.user_id == 1);
    old = a;
    assert(session_login(&store, &b, &request) == MCM_STATUS_DUPLICATE_LOGIN);
    strcpy(request.password, "wrong");
    assert(session_login(&store, &b, &request) == MCM_STATUS_INVALID_CREDENTIALS);
    assert(b.session_id == 0 && store.last_session_id == 1001);
    assert(session_login(&store, &a, &request) == MCM_STATUS_ALREADY_AUTHENTICATED);
    strcpy(request.password, "demo123");
    session_release(&store, &a);
    assert(a.session_id == 0 && a.user_id == 0);
    assert(session_login(&store, &b, &request) == 0 && b.session_id == 1002);
    session_release(&store, &old); /* Stale cleanup cannot remove a newer session. */
    assert(store.online[0] == b.session_id);
    session_release(&store, &b);
    store.last_session_id = UINT32_MAX - 1;
    assert(session_login(&store, &a, &request) == 0 && a.session_id == UINT32_MAX);
    session_release(&store, &a);
    assert(session_login(&store, &b, &request) == MCM_STATUS_INTERNAL_ERROR);
    assert(b.session_id == 0 && store.online[0] == 0);
    puts("PASS session: credentials, duplicate, cleanup, stale cleanup, UINT32_MAX exhaustion");
    return 0;
}
