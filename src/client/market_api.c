#include "client_market.h"
#include "../../include/enhanced.h"
#include <string.h>
#include <arpa/inet.h>

mcm_client_result mcm_client_init(mcm_market_client *out, int fd,
    mcm_frame_reader *reader, uint32_t *next_request_id,
    mcm_session *session, int timeout_ms) {
    if (!out || fd < 0 || !reader || !next_request_id || !session ||
        timeout_ms < 1 || timeout_ms > 60000) return MCM_CLIENT_INVALID_INPUT;
    mcm_market_client value;
    memset(&value, 0, sizeof value);
    value.fd = fd; value.reader = reader; value.next_request_id = next_request_id;
    value.session = session; value.timeout_ms = timeout_ms; value.usable = 1;
    *out = value;
    return MCM_CLIENT_OK;
}
const char *mcm_client_message(mcm_client_result r) {
    switch (r) {
    case MCM_CLIENT_OK: return "ok";
    case MCM_CLIENT_REMOTE_ERROR: return "server rejected request";
    case MCM_CLIENT_INVALID_INPUT: return "invalid input";
    case MCM_CLIENT_IO_ERROR: return "connection failed; login again and query write result";
    case MCM_CLIENT_PROTOCOL_ERROR: return "protocol error; close connection";
    case MCM_CLIENT_CLOSED: return "connection unusable";
    case MCM_CLIENT_ID_EXHAUSTED: return "request IDs exhausted; reconnect";
    default: return "unknown client result";
    }
}
static mcm_client_result protocol_error(mcm_market_client *c) {
    c->usable = 0; return MCM_CLIENT_PROTOCOL_ERROR;
}
static mcm_client_result prepare(mcm_market_client *c, const void *request, void *out) {
    if (!c || !request || !out || !c->reader || !c->next_request_id || !c->session ||
        c->fd < 0 || c->timeout_ms < 1 || c->timeout_ms > 60000) return MCM_CLIENT_INVALID_INPUT;
    c->last_request_id = 0; c->io_result = MCM_IO_OK; memset(&c->error, 0, sizeof c->error);
    return c->usable ? MCM_CLIENT_OK : MCM_CLIENT_CLOSED;
}
static mcm_client_result exchange(mcm_market_client *c, uint8_t type,
    const uint8_t *payload, size_t length, mcm_frame *response) {
    uint8_t wire[MCM_MAX_FRAME_SIZE];
    uint32_t id = *c->next_request_id;
    if (!id) { c->usable = 0; return MCM_CLIENT_ID_EXHAUSTED; }
    mcm_header header = {MCM_PROTOCOL_MAGIC, MCM_PROTOCOL_VERSION, type,
                        MCM_FLAGS_REQUEST, id, (uint32_t)length};
    if (mcm_encode_header(&header, wire, sizeof wire) != MCM_CODEC_OK) return protocol_error(c);
    memcpy(wire + MCM_HEADER_SIZE, payload, length);
    int64_t now = mcm_now_ms();
    if (now < 0) { c->io_result = MCM_IO_SYSTEM; c->usable = 0; return MCM_CLIENT_IO_ERROR; }
    c->last_request_id = id;
    *c->next_request_id = id == UINT32_MAX ? 0 : id + 1;
    size_t sent = 0;
    c->io_result = mcm_send_all(c->fd, wire, MCM_HEADER_SIZE + length,
                              now + c->timeout_ms, &sent);
    memset(wire, 0, sizeof wire);
    if (c->io_result == MCM_IO_OK)
        c->io_result = mcm_recv_frame(c->fd, c->reader, now + c->timeout_ms, response);
    if (c->io_result != MCM_IO_OK) {
        c->usable = 0;
        return c->io_result == MCM_IO_PROTOCOL ? MCM_CLIENT_PROTOCOL_ERROR : MCM_CLIENT_IO_ERROR;
    }
    if (response->header.request_id != id) return protocol_error(c);
    if (response->header.message_type == MCM_MSG_ERROR_RESPONSE &&
        response->header.flags == MCM_FLAGS_FAILURE) {
        mcm_error_response error;
        if (mcm_decode_error_response(response->payload, response->header.payload_length, &error) != MCM_CODEC_OK ||
            error.original_type != type) return protocol_error(c);
        c->error = error;
        if (error.status_code == MCM_STATUS_REQUEST_ID_CONFLICT ||
            error.status_code == MCM_STATUS_PAYLOAD_TOO_LARGE ||
            error.status_code == MCM_STATUS_UNSUPPORTED_VERSION) c->usable = 0;
        return MCM_CLIENT_REMOTE_ERROR;
    }
    if (response->header.message_type != type || response->header.flags != MCM_FLAGS_SUCCESS)
        return protocol_error(c);
    return MCM_CLIENT_OK;
}
static int page_matches(uint16_t count, uint32_t next, uint16_t requested) {
    return count <= requested && (!next || count == requested);
}
static int match_login(const mcm_market_client *c, const mcm_login_request *q, const mcm_login_success *v) {
    (void)q; (void)v; return c->session->user_id == 0 && c->session->session_id == 0;
}
static int match_post_item(const mcm_market_client *c, const mcm_post_item_request *q, const mcm_item *v) {
    return c->session->user_id && v->seller_id == c->session->user_id &&
        v->state == MCM_ITEM_AVAILABLE && v->price_cents == q->price_cents &&
        !memcmp(v->title, q->title, sizeof v->title) && !memcmp(v->description, q->description, sizeof v->description);
}
static int match_make_offer(const mcm_market_client *c, const mcm_make_offer_request *q, const mcm_offer *v) {
    return c->session->user_id && v->buyer_id == c->session->user_id && v->item_id == q->item_id &&
        v->price_cents == q->price_cents && v->state == MCM_OFFER_PENDING;
}
static int match_accept_offer(const mcm_market_client *c, const mcm_offer_id_request *q, const mcm_trade *v) {
    return c->session->user_id && v->seller_id == c->session->user_id && v->offer_id == q->offer_id;
}
static int match_agree_offer(const mcm_market_client *c, const mcm_offer_id_request *q, const mcm_offer *v) {
    return c->session->user_id && v->offer_id == q->offer_id &&
        (v->state == MCM_OFFER_PENDING || v->state == MCM_OFFER_ACCEPTED);
}
static int match_reject_offer(const mcm_market_client *c, const mcm_offer_id_request *q, const mcm_offer *v) {
    return c->session->user_id && v->offer_id == q->offer_id && v->state == MCM_OFFER_REJECTED && v->buyer_id != c->session->user_id;
}
static int match_confirm_trade(const mcm_market_client *c, const mcm_trade_id_request *q, const mcm_trade *v) {
    return c->session->user_id && v->trade_id == q->trade_id &&
        ((v->seller_id == c->session->user_id && v->seller_confirmed) ||
         (v->buyer_id == c->session->user_id && v->buyer_confirmed));
}
static int match_list_items(const mcm_market_client *c, const mcm_list_items_request *q, const mcm_item_page *v) {
    if (!c->session->user_id || !page_matches(v->count, v->next_after_id, q->limit)) return 0;
    for (unsigned i = 0; i < v->count; i++)
        if (v->records[i].item_id <= q->after_id ||
            (q->state_filter && v->records[i].state != q->state_filter)) return 0;
    return 1;
}
static int match_list_offers(const mcm_market_client *c, const mcm_list_offers_request *q, const mcm_offer_page *v) {
    if (!c->session->user_id || !page_matches(v->count, v->next_after_id, q->limit)) return 0;
    for (unsigned i = 0; i < v->count; i++) {
        const mcm_offer *r = &v->records[i];
        if (r->offer_id <= q->after_id || (q->item_id && r->item_id != q->item_id) ||
            (q->state_filter && r->state != q->state_filter) ||
            (q->scope == 1 && r->buyer_id != c->session->user_id) ||
            (q->scope == 0 && r->buyer_id == c->session->user_id)) return 0;
    }
    return 1;
}
static int match_list_trades(const mcm_market_client *c, const mcm_list_trades_request *q, const mcm_trade_page *v) {
    if (!c->session->user_id || !page_matches(v->count, v->next_after_id, q->limit)) return 0;
    for (unsigned i = 0; i < v->count; i++) {
        const mcm_trade *r = &v->records[i];
        if (r->trade_id <= q->after_id || (q->item_id && r->item_id != q->item_id) ||
            (q->state_filter && r->state != q->state_filter) ||
            (r->seller_id != c->session->user_id && r->buyer_id != c->session->user_id) ||
            (q->role_filter == 1 && r->seller_id != c->session->user_id) ||
            (q->role_filter == 2 && r->buyer_id != c->session->user_id)) return 0;
    }
    return 1;
}

#define CLIENT_CALL(name, request_type, result_type, message, commit) \
mcm_client_result mcm_client_##name(mcm_market_client *c, const mcm_##request_type *q, mcm_##result_type *out) { \
    uint8_t payload[MCM_MAX_PAYLOAD_SIZE]; mcm_frame frame; mcm_##result_type value; \
    mcm_client_result r = prepare(c, q, out); \
    if (r != MCM_CLIENT_OK) return r; \
    if (mcm_encode_##request_type(q, payload, sizeof payload) != MCM_CODEC_OK) return MCM_CLIENT_INVALID_INPUT; \
    r = exchange(c, message, payload, MCM_##request_type##_LENGTH, &frame); \
    memset(payload, 0, sizeof payload); \
    if (r != MCM_CLIENT_OK) return r; \
    if (mcm_decode_##result_type(frame.payload, frame.header.payload_length, &value) != MCM_CODEC_OK || \
        !match_##name(c, q, &value)) return protocol_error(c); \
    commit; *out = value; return MCM_CLIENT_OK; \
}
#define MCM_login_request_LENGTH MCM_LOGIN_REQUEST_SIZE
#define MCM_post_item_request_LENGTH MCM_POST_ITEM_REQUEST_SIZE
#define MCM_list_items_request_LENGTH MCM_LIST_ITEMS_REQUEST_SIZE
#define MCM_make_offer_request_LENGTH MCM_MAKE_OFFER_REQUEST_SIZE
#define MCM_offer_id_request_LENGTH MCM_OFFER_ID_REQUEST_SIZE
#define MCM_trade_id_request_LENGTH MCM_TRADE_ID_REQUEST_SIZE
#define MCM_list_offers_request_LENGTH MCM_LIST_OFFERS_REQUEST_SIZE
#define MCM_list_trades_request_LENGTH MCM_LIST_TRADES_REQUEST_SIZE
CLIENT_CALL(login, login_request, login_success, MCM_MSG_LOGIN,
    c->session->session_id = value.session_id; c->session->user_id = value.user_id)
CLIENT_CALL(post_item, post_item_request, item, MCM_MSG_POST_ITEM, (void)0)
CLIENT_CALL(list_items, list_items_request, item_page, MCM_MSG_LIST_ITEMS, (void)0)
CLIENT_CALL(make_offer, make_offer_request, offer, MCM_MSG_MAKE_OFFER, (void)0)
CLIENT_CALL(accept_offer, offer_id_request, trade, MCM_MSG_ACCEPT_OFFER, (void)0)
CLIENT_CALL(agree_offer, offer_id_request, offer, MCM_MSG_AGREE_OFFER, (void)0)
CLIENT_CALL(reject_offer, offer_id_request, offer, MCM_MSG_REJECT_OFFER, (void)0)
CLIENT_CALL(confirm_trade, trade_id_request, trade, MCM_MSG_CONFIRM_TRADE, (void)0)
CLIENT_CALL(list_offers, list_offers_request, offer_page, MCM_MSG_LIST_OFFERS, (void)0)
CLIENT_CALL(list_trades, list_trades_request, trade_page, MCM_MSG_LIST_TRADES, (void)0)
#undef CLIENT_CALL


mcm_client_result mcm_client_agree_at_price(mcm_market_client *c,
    const mcm_offer_id_request *q, uint32_t price_cents, mcm_offer *out)
{
    mcm_client_result rc=prepare(c,q,out);
    if (rc!=MCM_CLIENT_OK) return rc;
    if (!q->offer_id || !price_cents || price_cents>MCM_PRICE_MAX_CENTS) return MCM_CLIENT_INVALID_INPUT;
    uint32_t request[2]={htonl(q->offer_id),0}, displayed;
    mcm_frame frame;
    rc=exchange(c,MCM_MSG_THREAD_TERMS,(const uint8_t *)request,sizeof request,&frame);
    if (rc!=MCM_CLIENT_OK) return rc;
    if (frame.header.payload_length<32 || (frame.header.payload_length-32)%264 ||
        memcmp(frame.payload,request,4)) return protocol_error(c);
    memcpy(&displayed,frame.payload+16,4);
    if (ntohl(displayed)!=price_cents) return MCM_CLIENT_INVALID_INPUT;
    /* Pin the second request to the version read with this exact price. */
    memcpy(&request[1],frame.payload+24,4);
    rc=exchange(c,MCM_MSG_AGREE_PRICE,(const uint8_t *)request,sizeof request,&frame);
    if (rc!=MCM_CLIENT_OK) return rc;
    mcm_offer agreed;
    if (mcm_decode_offer(frame.payload,frame.header.payload_length,&agreed)!=MCM_CODEC_OK ||
        !match_agree_offer(c,q,&agreed) || agreed.price_cents!=price_cents) return protocol_error(c);
    *out=agreed;
    return MCM_CLIENT_OK;
}
