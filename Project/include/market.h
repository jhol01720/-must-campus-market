#ifndef MCM_MARKET_H
#define MCM_MARKET_H

#include <stdint.h>

/* Session state: identity bound to this TCP connection.
 * Both fields are zero before login; neither is a reconnect credential.
 * Item/offer/trade records below follow the wire format defined in protocol.h. */
typedef struct {
    uint32_t session_id;
    uint32_t user_id;
} mcm_session;

#define MCM_ITEM_TITLE_SIZE 64u
#define MCM_ITEM_DESCRIPTION_SIZE 256u
#define MCM_PRICE_MIN_CENTS 1u
#define MCM_PRICE_MAX_CENTS 9999999u
#define MCM_MAX_ITEMS 1024u
#define MCM_MAX_OFFERS 8192u
#define MCM_MAX_TRADES 1024u

enum { MCM_ITEM_AVAILABLE = 1, MCM_ITEM_RESERVED = 2, MCM_ITEM_COMPLETED = 3, MCM_ITEM_OFF_SHELF = 4 };
enum { MCM_OFFER_PENDING = 1, MCM_OFFER_ACCEPTED = 2,
       MCM_OFFER_REJECTED = 3, MCM_OFFER_INVALIDATED = 4, MCM_OFFER_INQUIRY = 5 };
enum { MCM_TRADE_RESERVED = 2, MCM_TRADE_COMPLETED = 3, MCM_TRADE_CANCELLED = 4 };

typedef struct {
    uint32_t item_id, seller_id, price_cents;
    uint8_t state;
    char title[MCM_ITEM_TITLE_SIZE];
    char description[MCM_ITEM_DESCRIPTION_SIZE];
    /* Zero for a fixed price or an unpriced item. An expected amount uses
     * price_cents as its lower bound and this inclusive upper bound. */
    uint32_t expected_max_cents;
} mcm_item;
typedef struct {
    uint32_t offer_id, item_id, buyer_id, price_cents, trade_id;
    uint8_t state;
} mcm_offer;
typedef struct {
    uint32_t trade_id, item_id, offer_id, seller_id, buyer_id, price_cents;
    uint8_t state, seller_confirmed, buyer_confirmed;
} mcm_trade;

#endif
