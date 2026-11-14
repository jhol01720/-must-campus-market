/* B's API integration probe, intentionally separate from A's interactive CLI. */
#include "client_market.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

typedef struct {
    int fd;
    uint32_t next;
    mcm_session session;
    mcm_frame_reader reader;
    mcm_market_client api;
} peer;

static void connect_peer(peer *p, unsigned port) {
    memset(p, 0, sizeof *p); p->next = 1;
    assert(mcm_tcp_connect("127.0.0.1", (uint16_t)port, 1000, &p->fd) == MCM_IO_OK);
    mcm_frame_reader_init(&p->reader);
    assert(mcm_client_init(&p->api, p->fd, &p->reader, &p->next, &p->session, 1000) == MCM_CLIENT_OK);
}
static void login_peer(peer *p, const char *name) {
    mcm_login_request request = {{0}, {0}};
    mcm_login_success success;
    strcpy(request.student_id, name); strcpy(request.password, "demo123");
    for (int attempt = 0; attempt < 50; attempt++) {
        mcm_client_result r = mcm_client_login(&p->api, &request, &success);
        if (r == MCM_CLIENT_OK) return;
        assert(r == MCM_CLIENT_REMOTE_ERROR && p->api.error.status_code == 1003);
        struct timespec pause = {0, 10000000}; nanosleep(&pause, NULL);
    }
    assert(!"login did not recover after disconnect");
}
static void flow(unsigned port) {
    peer seller, b1, b2;
    connect_peer(&seller, port); connect_peer(&b1, port); connect_peer(&b2, port);
    mcm_list_items_request list = {0, 10, 0}; mcm_item_page items;
    assert(mcm_client_list_items(&seller.api, &list, &items) == MCM_CLIENT_REMOTE_ERROR);
    assert(seller.api.error.status_code == 1002 && seller.api.usable);
    login_peer(&seller, "demo_seller"); login_peer(&b1, "demo_buyer1"); login_peer(&b2, "demo_buyer2");
    assert(mcm_client_list_items(&seller.api, &list, &items) == MCM_CLIENT_OK && items.count == 0);
    mcm_post_item_request post = {{0}, {0}, 20000};
    strcpy(post.title, "显示器"); strcpy(post.description, "九成新");
    mcm_item item;
    for (unsigned i = 1; i <= 11; i++) {
        assert(mcm_client_post_item(&seller.api, &post, &item) == MCM_CLIENT_OK);
        assert(item.item_id == i && item.seller_id == 1 && !strcmp(item.title, "显示器"));
    }
    assert(mcm_client_list_items(&b1.api, &list, &items) == MCM_CLIENT_OK);
    assert(items.count == 10 && items.next_after_id == 10 && items.records[9].item_id == 10);
    list.after_id = items.next_after_id;
    assert(mcm_client_list_items(&b1.api, &list, &items) == MCM_CLIENT_OK && items.count == 1 && items.next_after_id == 0);
    assert(items.records[0].item_id == 11);
    list.after_id = UINT32_MAX;
    assert(mcm_client_list_items(&b1.api, &list, &items) == MCM_CLIENT_OK && items.count == 0);
    unsigned previous = b1.next; list.limit = 0;
    assert(mcm_client_list_items(&b1.api, &list, &items) == MCM_CLIENT_INVALID_INPUT && b1.next == previous);
    mcm_make_offer_request offer_request = {1, 18000}; mcm_offer offer1, offer2, offer3;
    assert(mcm_client_make_offer(&seller.api, &offer_request, &offer1) == MCM_CLIENT_REMOTE_ERROR && seller.api.error.status_code == 2004);
    assert(mcm_client_make_offer(&b1.api, &offer_request, &offer1) == MCM_CLIENT_OK);
    assert(mcm_client_make_offer(&b1.api, &offer_request, &offer2) == MCM_CLIENT_REMOTE_ERROR && b1.api.error.status_code == 2005);
    assert(mcm_client_make_offer(&b2.api, &offer_request, &offer2) == MCM_CLIENT_OK);
    mcm_list_offers_request offers_query = {1, 0, 10, 0, 0}; mcm_offer_page offers;
    assert(mcm_client_list_offers(&seller.api, &offers_query, &offers) == MCM_CLIENT_OK && offers.count == 2);
    assert(mcm_client_list_offers(&b1.api, &offers_query, &offers) == MCM_CLIENT_REMOTE_ERROR && b1.api.error.status_code == 2004);
    offers_query.scope = 1;
    assert(mcm_client_list_offers(&b1.api, &offers_query, &offers) == MCM_CLIENT_OK && offers.count == 1);
    mcm_offer_id_request reject = {offer2.offer_id};
    assert(mcm_client_reject_offer(&seller.api, &reject, &offer2) == MCM_CLIENT_OK && offer2.state == MCM_OFFER_REJECTED);
    assert(mcm_client_reject_offer(&seller.api, &reject, &offer2) == MCM_CLIENT_OK && offer2.state == MCM_OFFER_REJECTED);
    assert(mcm_client_make_offer(&b2.api, &offer_request, &offer3) == MCM_CLIENT_OK);
    mcm_offer_id_request accept = {offer1.offer_id}; mcm_trade trade;
    assert(mcm_client_accept_offer(&b2.api, &accept, &trade) == MCM_CLIENT_REMOTE_ERROR && b2.api.error.status_code == 2004);
    assert(mcm_client_accept_offer(&seller.api, &accept, &trade) == MCM_CLIENT_OK && trade.state == MCM_TRADE_RESERVED);
    assert(trade.price_cents == 18000 && trade.buyer_id == 2 && trade.seller_confirmed == 0);
    uint32_t trade_id = trade.trade_id;
    assert(mcm_client_accept_offer(&seller.api, &accept, &trade) == MCM_CLIENT_OK && trade.trade_id == trade_id);
    assert(mcm_client_list_offers(&b2.api, &offers_query, &offers) == MCM_CLIENT_OK);
    assert(offers.count == 2 && offers.records[0].state == 3 && offers.records[1].state == 4);
    mcm_trade_id_request confirm = {trade_id};
    assert(mcm_client_confirm_trade(&b2.api, &confirm, &trade) == MCM_CLIENT_REMOTE_ERROR && b2.api.error.status_code == 2004);
    assert(mcm_client_confirm_trade(&seller.api, &confirm, &trade) == MCM_CLIENT_OK && trade.state == 2 && trade.seller_confirmed);
    close(b1.fd); connect_peer(&b1, port); login_peer(&b1, "demo_buyer1");
    mcm_list_trades_request trades_query = {0, 0, 10, 0, 0}; mcm_trade_page trades;
    assert(mcm_client_list_trades(&b1.api, &trades_query, &trades) == MCM_CLIENT_OK && trades.count == 1);
    assert(trades.records[0].trade_id == trade_id && trades.records[0].seller_confirmed == 1);
    assert(mcm_client_list_trades(&b2.api, &trades_query, &trades) == MCM_CLIENT_OK && trades.count == 0);
    assert(mcm_client_confirm_trade(&b1.api, &confirm, &trade) == MCM_CLIENT_OK && trade.state == 3 && trade.buyer_confirmed);
    assert(mcm_client_confirm_trade(&b1.api, &confirm, &trade) == MCM_CLIENT_OK && trade.trade_id == trade_id);
    assert(mcm_client_accept_offer(&seller.api, &accept, &trade) == MCM_CLIENT_OK && trade.state == 3);
    list.after_id = 0; list.limit = 10; list.state_filter = 3;
    assert(mcm_client_list_items(&seller.api, &list, &items) == MCM_CLIENT_OK && items.count == 1 && items.records[0].item_id == 1);
    close(seller.fd); close(b1.fd); close(b2.fd);
    puts("API flow passed: 8 operations, 3 C peers, pagination, permissions, reject/accept, reconnect, both confirms");
}

static void call(unsigned port, const char *op, int expected, unsigned code, uint32_t next) {
    peer p; connect_peer(&p, port); p.next = next; p.session.session_id = 1; p.session.user_id = 1;
    p.api.timeout_ms = 150;
    union { mcm_item item; mcm_item_page items; mcm_offer offer; mcm_offer_page offers;
            mcm_trade trade; mcm_trade_page trades; } out, saved;
    memset(&out, 0xa5, sizeof out); memcpy(&saved, &out, sizeof saved);
    mcm_client_result result;
    if (!strcmp(op, "post")) {
        mcm_post_item_request q = {{0}, {0}, 20000}; strcpy(q.title, "显示器"); strcpy(q.description, "九成新");
        result = mcm_client_post_item(&p.api, &q, &out.item);
    } else if (!strcmp(op, "offer")) {
        p.session.user_id = 2; mcm_make_offer_request q = {1, 18000};
        result = mcm_client_make_offer(&p.api, &q, &out.offer);
    } else if (!strcmp(op, "accept") || !strcmp(op, "reject")) {
        mcm_offer_id_request q = {1};
        result = !strcmp(op, "accept") ? mcm_client_accept_offer(&p.api, &q, &out.trade) : mcm_client_reject_offer(&p.api, &q, &out.offer);
    } else if (!strcmp(op, "confirm")) {
        mcm_trade_id_request q = {1}; result = mcm_client_confirm_trade(&p.api, &q, &out.trade);
    } else if (!strncmp(op, "offers", 6)) {
        mcm_list_offers_request q = {1, 0, 10, 0, 0};
        if (!strcmp(op, "offers-sent")) { q.scope = 1; p.session.user_id = 2; }
        result = mcm_client_list_offers(&p.api, &q, &out.offers);
    } else if (!strncmp(op, "trades", 6)) {
        mcm_list_trades_request q = {0, 0, 10, 0, 0};
        if (!strcmp(op, "trades-buyer")) q.role_filter = 2;
        result = mcm_client_list_trades(&p.api, &q, &out.trades);
    } else {
        mcm_list_items_request q = {0, 10, 0};
        if (!strcmp(op, "items-limit")) q.limit = 1;
        if (!strcmp(op, "items-after")) q.after_id = 10;
        if (!strcmp(op, "items-filter")) q.state_filter = 2;
        if (!strcmp(op, "items-invalid")) q.limit = 0;
        result = mcm_client_list_items(&p.api, &q, &out.items);
    }
    if (result != expected) fprintf(stderr, "op=%s result=%d expected=%d io=%d\n", op, result, expected, p.api.io_result);
    assert((int)result == expected);
    if (result != MCM_CLIENT_OK) assert(!memcmp(&out, &saved, sizeof out));
    if (result == MCM_CLIENT_REMOTE_ERROR) assert(p.api.error.status_code == code);
    if (result == MCM_CLIENT_IO_ERROR || result == MCM_CLIENT_PROTOCOL_ERROR || result == MCM_CLIENT_ID_EXHAUSTED) assert(!p.api.usable);
    if (!p.api.usable) {
        mcm_list_items_request q = {0, 10, 0};
        assert(mcm_client_list_items(&p.api, &q, &out.items) == MCM_CLIENT_CLOSED);
        assert(!memcmp(&out, &saved, sizeof out));
    }
    if (result == MCM_CLIENT_INVALID_INPUT) assert(p.next == next && p.api.last_request_id == 0);
    if (result == MCM_CLIENT_OK && next == UINT32_MAX) assert(p.next == 0);
    close(p.fd); puts("API probe passed");
}
int main(int argc, char **argv) {
    assert(argc >= 3);
    unsigned port = (unsigned)strtoul(argv[2], NULL, 10);
    if (!strcmp(argv[1], "flow")) flow(port);
    else { assert(argc == 7); call(port, argv[3], atoi(argv[4]), (unsigned)atoi(argv[5]), (uint32_t)strtoul(argv[6], NULL, 10)); }
    return 0;
}
