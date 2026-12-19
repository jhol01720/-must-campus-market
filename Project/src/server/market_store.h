#ifndef MCM_SERVER_MARKET_STORE_H
#define MCM_SERVER_MARKET_STORE_H

#include "protocol.h"
#include "../../include/enhanced.h"

/* One process-owned, zero-initialized store shared by all connections.
 * Append-only arrays are ordered by ID, including terminal records.
 * Allocate on the heap; disconnect never releases business records. */
typedef struct {
    mcm_enhanced enhanced;
    mcm_item items[MCM_MAX_ITEMS];
    mcm_offer offers[MCM_MAX_OFFERS];
    mcm_trade trades[MCM_MAX_TRADES];
    size_t item_count, offer_count, trade_count;
    uint32_t last_item_id, last_offer_id, last_trade_id, last_event_id;
    struct market_runtime *runtime; /* Never serialized; NULL for memory-only unit tests. */
} market_store;

/* Called synchronously by the single-threaded select loop after cache checks.
 * user_id=0 means unauthenticated; format validation still happens first.
 * Caller reserves MCM_MAX_FRAME_SIZE bytes in its send queue before calling.
 * On success, encodes the whole frame, commits changes, publishes it and returns 0.
 * On failure, returns a wire status; store and outputs remain unchanged.
 * header/payload/output/size/store must be disjoint, non-NULL objects. */
void market_invalidate_offers(market_store *, uint32_t item_id);
uint16_t market_publish_item(market_store *, uint32_t, const mcm_header *, mcm_item *,
                             uint8_t *, size_t, size_t *);
uint16_t market_dispatch(market_store *store, uint32_t user_id,
                         const mcm_header *header, const uint8_t *payload,
                         uint8_t *response, size_t capacity, size_t *size);

#endif
