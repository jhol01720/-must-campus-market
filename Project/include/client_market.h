#ifndef MCM_CLIENT_MARKET_H
#define MCM_CLIENT_MARKET_H

#include "market.h"
#include "net_io.h"

/* This module borrows the existing login client's socket, reader, counter and
 * session. It never closes/reconnects/replays. All are single-threaded and must
 * outlive the context. The login path MUST share the same reader/counter/session.
 * See src/client/client.c for an example using a shared connection. */
typedef enum {
    MCM_CLIENT_OK = 0,
    MCM_CLIENT_REMOTE_ERROR = 1,
    MCM_CLIENT_INVALID_INPUT = -1,
    MCM_CLIENT_IO_ERROR = -2,
    MCM_CLIENT_PROTOCOL_ERROR = -3,
    MCM_CLIENT_CLOSED = -4,
    MCM_CLIENT_ID_EXHAUSTED = -5
} mcm_client_result;

typedef struct {
    int fd, timeout_ms, usable;
    mcm_frame_reader *reader;
    uint32_t *next_request_id;
    mcm_session *session;
    uint32_t last_request_id;       /* 0 if this call sent no request */
    mcm_io_result io_result;
    mcm_error_response error;        /* valid only for REMOTE_ERROR */
} mcm_market_client;

/* reader is already initialized; counter starts at 1 on a new connection.
 * On init failure out is untouched. timeout_ms is 1..60000. */
mcm_client_result mcm_client_init(mcm_market_client *out, int fd,
    mcm_frame_reader *reader, uint32_t *next_request_id,
    mcm_session *session, int timeout_ms);
const char *mcm_client_message(mcm_client_result result);

/* All input/output/context objects must be distinct and non-NULL. Zero-fill
 * request text arrays before use. Success fills out; every failure leaves out
 * unchanged. Invalid inputs send nothing and do not consume a request ID.
 * Remote errors keep the connection unless usable becomes 0. Any IO/protocol
 * failure makes usable=0: caller closes fd and exits; writes may have committed.
 * One absolute deadline covers send+receive, no automatic retry.
 * Login is optional: existing login_exchange can be retained with shared state. */
mcm_client_result mcm_client_login(mcm_market_client *c,
    const mcm_login_request *request, mcm_login_success *out);
mcm_client_result mcm_client_post_item(mcm_market_client *c,
    const mcm_post_item_request *request, mcm_item *out);
mcm_client_result mcm_client_list_items(mcm_market_client *c,
    const mcm_list_items_request *request, mcm_item_page *out);
mcm_client_result mcm_client_make_offer(mcm_market_client *c,
    const mcm_make_offer_request *request, mcm_offer *out);
mcm_client_result mcm_client_accept_offer(mcm_market_client *c,
    const mcm_offer_id_request *request, mcm_trade *out);
mcm_client_result mcm_client_agree_at_price(mcm_market_client *c,
    const mcm_offer_id_request *query, uint32_t price_cents, mcm_offer *out);
mcm_client_result mcm_client_agree_offer(mcm_market_client *c,
    const mcm_offer_id_request *request, mcm_offer *out);
mcm_client_result mcm_client_reject_offer(mcm_market_client *c,
    const mcm_offer_id_request *request, mcm_offer *out);
mcm_client_result mcm_client_confirm_trade(mcm_market_client *c,
    const mcm_trade_id_request *request, mcm_trade *out);
mcm_client_result mcm_client_list_offers(mcm_market_client *c,
    const mcm_list_offers_request *request, mcm_offer_page *out);
mcm_client_result mcm_client_list_trades(mcm_market_client *c,
    const mcm_list_trades_request *request, mcm_trade_page *out);

#endif
