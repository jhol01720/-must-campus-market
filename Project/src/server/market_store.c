#include "market_runtime.h"
#include "enhanced.h"

#include <stdbool.h>
#include <string.h>

/* IDs are increasing but need not be array indices (including at exhaustion). */
#define DEFINE_FIND(name, plural, id) \
    static mcm_##name *find_##name(market_store *s, uint32_t wanted) \
    { \
        size_t lo = 0, hi = s->name##_count; \
        while (lo < hi) { \
            size_t mid = lo + (hi - lo) / 2; \
            if (s->plural[mid].id < wanted) lo = mid + 1; \
            else hi = mid; \
        } \
        return lo < s->name##_count && s->plural[lo].id == wanted \
            ? &s->plural[lo] : NULL; \
    }
DEFINE_FIND(item, items, item_id)
DEFINE_FIND(offer, offers, offer_id)
DEFINE_FIND(trade, trades, trade_id)
#undef DEFINE_FIND

static bool linked_trade(const mcm_item *item, const mcm_offer *offer,
                         const mcm_trade *trade)
{
    return item != NULL && offer != NULL && trade != NULL &&
        trade->item_id == item->item_id && trade->offer_id == offer->offer_id &&
        offer->item_id == item->item_id && offer->trade_id == trade->trade_id &&
        offer->state == MCM_OFFER_ACCEPTED &&
        trade->seller_id == item->seller_id && trade->buyer_id == offer->buyer_id &&
        trade->price_cents == offer->price_cents &&
        (trade->state == MCM_TRADE_CANCELLED || item->state == trade->state);
}

void market_invalidate_offers(market_store *s, uint32_t item_id) {
    for (size_t i=0; i<s->offer_count; ++i) {
        mcm_offer *offer=&s->offers[i];
        if (offer->item_id==item_id &&
            (offer->state==MCM_OFFER_PENDING || offer->state==MCM_OFFER_INQUIRY))
            offer->state=MCM_OFFER_INVALIDATED;
    }
}

uint16_t market_publish_item(market_store *s, uint32_t user, const mcm_header *h,
                             mcm_item *item, uint8_t *out, size_t cap, size_t *size) {
    if (s->item_count >= MCM_MAX_ITEMS || s->last_item_id == UINT32_MAX ||
        s->last_event_id == UINT32_MAX) return MCM_STATUS_RESOURCE_LIMIT;
    item->item_id = s->last_item_id + 1;
    item->seller_id = user;
    item->state = MCM_ITEM_AVAILABLE;
    uint8_t wire[MCM_HEADER_SIZE + MCM_ITEM_WIRE_SIZE];
    if (mcm_encode_ext_item(item, wire + MCM_HEADER_SIZE, MCM_ITEM_WIRE_SIZE) != MCM_CODEC_OK)
        return MCM_STATUS_INVALID_MESSAGE;
    mcm_header reply = *h;
    reply.flags = MCM_FLAGS_SUCCESS;
    reply.payload_length = MCM_ITEM_WIRE_SIZE;
    if (cap < sizeof wire || mcm_encode_header(&reply, wire, sizeof wire) != MCM_CODEC_OK)
        return MCM_STATUS_INTERNAL_ERROR;
    uint16_t status = enhanced_match(s, item);
    if (status) return status;
    if (!item->price_cents || item->expected_max_cents)
        s->enhanced.has_deals = s->enhanced.has_negotiation = 1;
    s->items[s->item_count++] = *item;
    s->last_item_id = item->item_id;
    ++s->last_event_id;
    memcpy(out, wire, sizeof wire);
    *size = sizeof wire;
    return 0;
}

uint16_t market_dispatch(market_store *s, uint32_t user_id,
                         const mcm_header *header, const uint8_t *payload,
                         uint8_t *response, size_t capacity, size_t *size)
{
    union {
        mcm_post_item_request post;
        mcm_list_items_request items;
        mcm_make_offer_request make;
        mcm_offer_id_request offer;
        mcm_trade_id_request trade;
        mcm_list_offers_request offers;
        mcm_list_trades_request trades;
    } request;
    union {
        mcm_item_page items;
        mcm_offer_page offers;
        mcm_trade_page trades;
    } page = {0};
    mcm_item item = {0}, *item_target = NULL;
    mcm_offer offer = {0}, *offer_target = NULL;
    mcm_trade trade = {0}, *trade_target = NULL;
    bool add_offer = false, add_trade = false;
    bool event = false;
    uint8_t frame[MCM_MAX_FRAME_SIZE];
    size_t payload_size = 0, i;
    mcm_codec_result result;
    mcm_header reply;

    if (s == NULL || header == NULL || payload == NULL || response == NULL || size == NULL)
        return MCM_STATUS_INTERNAL_ERROR;
    if (mcm_validate_header(header) != MCM_CODEC_OK || header->flags != MCM_FLAGS_REQUEST)
        return MCM_STATUS_INVALID_MESSAGE;
    if (enhanced_type(header->message_type))
        return enhanced_dispatch(s,user_id,header,payload,response,capacity,size);
    uint8_t type=header->message_type;
    bool extended_list=type==MCM_MSG_DEAL_OFFERS || type==MCM_MSG_DEAL_TRADES;
    if (type==MCM_MSG_DEAL_OFFERS) type=MCM_MSG_LIST_OFFERS;
    if (type==MCM_MSG_DEAL_TRADES) type=MCM_MSG_LIST_TRADES;
    switch (type) {
    case MCM_MSG_POST_ITEM:
        result = mcm_decode_post_item_request(payload, header->payload_length, &request.post); break;
    case MCM_MSG_LIST_ITEMS:
        result = mcm_decode_list_items_request(payload, header->payload_length, &request.items); break;
    case MCM_MSG_MAKE_OFFER:
        result = mcm_decode_make_offer_request(payload, header->payload_length, &request.make); break;
    case MCM_MSG_ACCEPT_OFFER:
    case MCM_MSG_REJECT_OFFER:
        result = mcm_decode_offer_id_request(payload, header->payload_length, &request.offer); break;
    case MCM_MSG_CONFIRM_TRADE:
        result = mcm_decode_trade_id_request(payload, header->payload_length, &request.trade); break;
    case MCM_MSG_LIST_OFFERS:
        result = mcm_decode_list_offers_request(payload, header->payload_length, &request.offers); break;
    case MCM_MSG_LIST_TRADES:
        result = mcm_decode_list_trades_request(payload, header->payload_length, &request.trades); break;
    default: return MCM_STATUS_INVALID_MESSAGE;
    }
    if (result != MCM_CODEC_OK)
        return MCM_STATUS_INVALID_MESSAGE;
    if (user_id == 0)
        return MCM_STATUS_UNAUTHORIZED;

    /* Prepare local replacements only. Nothing below writes to the store until
     * the whole response has been encoded and checked against caller capacity. */
    switch (type) {
    case MCM_MSG_POST_ITEM:
        item.price_cents = request.post.price_cents;
        memcpy(item.title, request.post.title, sizeof item.title);
        memcpy(item.description, request.post.description, sizeof item.description);
        return market_publish_item(s, user_id, header, &item, response, capacity, size);
    case MCM_MSG_LIST_ITEMS:
        for (i = 0; i < s->item_count; ++i) {
            const mcm_item *p = &s->items[i];
            if (!p->price_cents || p->expected_max_cents || p->state == MCM_ITEM_OFF_SHELF || p->item_id <= request.items.after_id ||
                (request.items.state_filter && p->state != request.items.state_filter))
                continue;
            if (page.items.count == request.items.limit) {
                page.items.next_after_id = page.items.records[page.items.count - 1].item_id;
                break;
            }
            page.items.records[page.items.count++] = *p;
        }
        break;
    case MCM_MSG_MAKE_OFFER: {
        const mcm_item *p = find_item(s, request.make.item_id);
        if (p == NULL) return MCM_STATUS_NOT_FOUND;
        if (p->seller_id == user_id) return MCM_STATUS_FORBIDDEN;
        if (p->state != MCM_ITEM_AVAILABLE) return MCM_STATUS_ITEM_NOT_AVAILABLE;
        for (i = 0; i < s->offer_count; ++i) {
            const mcm_offer *o = &s->offers[i];
            if (o->item_id == p->item_id && o->buyer_id == user_id && (o->state == MCM_OFFER_PENDING || o->state == MCM_OFFER_INQUIRY))
                return MCM_STATUS_CONFLICT;
        }
        if (s->offer_count >= MCM_MAX_OFFERS || s->last_offer_id == UINT32_MAX)
            return MCM_STATUS_RESOURCE_LIMIT;
        offer.offer_id = s->last_offer_id + 1;
        offer.item_id = p->item_id;
        offer.buyer_id = user_id;
        offer.price_cents = request.make.price_cents;
        offer.state = MCM_OFFER_PENDING;
        offer_target = &s->offers[s->offer_count];
        add_offer = true;
        break;
    }
    case MCM_MSG_ACCEPT_OFFER:
    case MCM_MSG_REJECT_OFFER: {
        mcm_offer *o = find_offer(s, request.offer.offer_id);
        mcm_item *p;
        if (o == NULL) return MCM_STATUS_NOT_FOUND;
        p = find_item(s, o->item_id);
        if (p == NULL) return MCM_STATUS_INTERNAL_ERROR;
        if (p->seller_id != user_id) return MCM_STATUS_FORBIDDEN;
        offer = *o;
        if (header->message_type == MCM_MSG_REJECT_OFFER) {
            if (o->state == MCM_OFFER_REJECTED) break;
            if (o->state != MCM_OFFER_PENDING) return MCM_STATUS_INVALID_STATE;
            if (p->state != MCM_ITEM_AVAILABLE) return MCM_STATUS_ITEM_NOT_AVAILABLE;
            offer.state = MCM_OFFER_REJECTED;
            offer_target = o;
            break;
        }
        if (o->state == MCM_OFFER_ACCEPTED) {
            mcm_trade *t = find_trade(s, o->trade_id);
            if (!linked_trade(p, o, t)) return MCM_STATUS_INTERNAL_ERROR;
            if (t->state == MCM_TRADE_CANCELLED) return MCM_STATUS_INVALID_STATE;
            trade = *t;
            break;
        }
        if (p->state != MCM_ITEM_AVAILABLE) return MCM_STATUS_ITEM_NOT_AVAILABLE;
        if (o->state != MCM_OFFER_PENDING) return MCM_STATUS_INVALID_STATE;
        uint8_t agreement = s->enhanced.agreements[o - s->offers];
        bool mutual_confirmation = agreement || (s->runtime && s->runtime->db) ||
                                   !p->price_cents || p->expected_max_cents;
        if (mutual_confirmation && agreement != MCM_BOTH_AGREE) return MCM_STATUS_INVALID_STATE;
        if (s->trade_count >= MCM_MAX_TRADES || s->last_trade_id == UINT32_MAX)
            return MCM_STATUS_RESOURCE_LIMIT;
        trade.trade_id = s->last_trade_id + 1;
        trade.item_id = p->item_id;
        trade.offer_id = o->offer_id;
        trade.seller_id = p->seller_id;
        trade.buyer_id = o->buyer_id;
        trade.price_cents = o->price_cents;
        trade.state = MCM_TRADE_RESERVED;
        trade_target = &s->trades[s->trade_count];
        add_trade = true;
        event = true;
        item = *p;
        item.state = MCM_ITEM_RESERVED;
        item_target = p;
        offer.state = MCM_OFFER_ACCEPTED;
        offer.trade_id = trade.trade_id;
        offer_target = o;
        break;
    }
    case MCM_MSG_CONFIRM_TRADE: {
        mcm_trade *t = find_trade(s, request.trade.trade_id);
        mcm_item *p;
        mcm_offer *o;
        if (t == NULL) return MCM_STATUS_NOT_FOUND;
        if (t->seller_id != user_id && t->buyer_id != user_id) return MCM_STATUS_FORBIDDEN;
        if (t->state == MCM_TRADE_CANCELLED) return MCM_STATUS_INVALID_STATE;
        p = find_item(s, t->item_id);
        o = find_offer(s, t->offer_id);
        if (!linked_trade(p, o, t)) return MCM_STATUS_INTERNAL_ERROR;
        trade = *t;
        uint8_t agreement = s->enhanced.agreements[o - s->offers];
        if (agreement || (s->runtime && s->runtime->db)) {
            if (user_id != t->buyer_id) return MCM_STATUS_FORBIDDEN;
            /* An imported course reservation records the buyer's offer and seller's
             * acceptance in its linked records, without enhanced consent bits. */
            if (agreement && agreement != MCM_BOTH_AGREE) return MCM_STATUS_INVALID_STATE;
            trade.seller_confirmed = trade.buyer_confirmed = 1;
        } else if (user_id == t->seller_id) trade.seller_confirmed = 1;
        else trade.buyer_confirmed = 1;
        if (trade.seller_confirmed && trade.buyer_confirmed) trade.state = MCM_TRADE_COMPLETED;
        if (trade.seller_confirmed == t->seller_confirmed &&
            trade.buyer_confirmed == t->buyer_confirmed) break;
        event = trade.state == MCM_TRADE_COMPLETED && t->state != MCM_TRADE_COMPLETED;
        trade_target = t;
        item = *p;
        item.state = trade.state;
        item_target = p;
        break;
    }
    case MCM_MSG_LIST_OFFERS: {
        const mcm_list_offers_request *q = &request.offers;
        if (q->item_id != 0) {
            const mcm_item *p = find_item(s, q->item_id);
            if (p == NULL) return MCM_STATUS_NOT_FOUND;
            if (q->scope == 0 && p->seller_id != user_id) return MCM_STATUS_FORBIDDEN;
        }
        for (i = 0; i < s->offer_count; ++i) {
            const mcm_offer *o = &s->offers[i];
            const mcm_item *p;
            if (!extended_list && !o->price_cents) continue;
            if (!extended_list && o->trade_id) {
                const mcm_trade *linked=find_trade(s,o->trade_id);
                if (linked && linked->state==MCM_TRADE_CANCELLED) continue;
            }
            if (o->offer_id <= q->after_id || (q->item_id && o->item_id != q->item_id) ||
                (q->state_filter && o->state != q->state_filter)) continue;
            p = find_item(s, o->item_id);
            if (p == NULL) return MCM_STATUS_INTERNAL_ERROR;
            if ((q->scope == 0 ? p->seller_id : o->buyer_id) != user_id) continue;
            if (page.offers.count == q->limit) {
                page.offers.next_after_id = page.offers.records[page.offers.count - 1].offer_id;
                break;
            }
            page.offers.records[page.offers.count++] = *o;
        }
        break;
    }
    case MCM_MSG_LIST_TRADES: {
        const mcm_list_trades_request *q = &request.trades;
        if (q->item_id != 0 && find_item(s, q->item_id) == NULL) return MCM_STATUS_NOT_FOUND;
        for (i = 0; i < s->trade_count; ++i) {
            const mcm_trade *t = &s->trades[i];
            if (!extended_list && t->state==MCM_TRADE_CANCELLED) continue;
            if (t->trade_id <= q->after_id || (q->item_id && t->item_id != q->item_id) ||
                (q->state_filter && t->state != q->state_filter)) continue;
            if ((t->seller_id != user_id && t->buyer_id != user_id) ||
                (q->role_filter == 1 && t->seller_id != user_id) ||
                (q->role_filter == 2 && t->buyer_id != user_id)) continue;
            if (!linked_trade(find_item(s, t->item_id), find_offer(s, t->offer_id), t))
                return MCM_STATUS_INTERNAL_ERROR;
            if (page.trades.count == q->limit) {
                page.trades.next_after_id = page.trades.records[page.trades.count - 1].trade_id;
                break;
            }
            page.trades.records[page.trades.count++] = *t;
        }
        break;
    }
    default: return MCM_STATUS_INVALID_MESSAGE;
    }

    switch (type) {
    case MCM_MSG_MAKE_OFFER:
    case MCM_MSG_REJECT_OFFER:
        payload_size = MCM_OFFER_WIRE_SIZE;
        result = mcm_encode_offer(&offer, frame + MCM_HEADER_SIZE, MCM_MAX_PAYLOAD_SIZE); break;
    case MCM_MSG_ACCEPT_OFFER:
    case MCM_MSG_CONFIRM_TRADE:
        payload_size = MCM_TRADE_WIRE_SIZE;
        result = mcm_encode_trade(&trade, frame + MCM_HEADER_SIZE, MCM_MAX_PAYLOAD_SIZE); break;
    case MCM_MSG_LIST_ITEMS:
        result = mcm_encode_item_page(&page.items, frame + MCM_HEADER_SIZE, MCM_MAX_PAYLOAD_SIZE, &payload_size); break;
    case MCM_MSG_LIST_OFFERS:
        result = (extended_list ? mcm_encode_ext_offer_page : mcm_encode_offer_page)(&page.offers, frame + MCM_HEADER_SIZE, MCM_MAX_PAYLOAD_SIZE, &payload_size); break;
    case MCM_MSG_LIST_TRADES:
        result = (extended_list ? mcm_encode_ext_trade_page : mcm_encode_trade_page)(&page.trades, frame + MCM_HEADER_SIZE, MCM_MAX_PAYLOAD_SIZE, &payload_size); break;
    default: return MCM_STATUS_INVALID_MESSAGE;
    }
    if (result != MCM_CODEC_OK || capacity < MCM_HEADER_SIZE + payload_size)
        return MCM_STATUS_INTERNAL_ERROR;
    reply = *header;
    reply.flags = MCM_FLAGS_SUCCESS;
    reply.payload_length = (uint32_t)payload_size;
    if (mcm_encode_header(&reply, frame, sizeof(frame)) != MCM_CODEC_OK)
        return MCM_STATUS_INTERNAL_ERROR;

    if (event && s->last_event_id == UINT32_MAX) return MCM_STATUS_RESOURCE_LIMIT;

    /* No fallible operations, allocations or I/O after this commit point. */
    if (event) ++s->last_event_id;
    if (item_target != NULL) *item_target = item;
    if (offer_target != NULL) *offer_target = offer;
    if (trade_target != NULL) *trade_target = trade;
    if (add_offer) { ++s->offer_count; s->last_offer_id = offer.offer_id; }
    if (add_trade) {
        ++s->trade_count;
        s->last_trade_id = trade.trade_id;
        market_invalidate_offers(s, item.item_id);
    }
    memcpy(response, frame, MCM_HEADER_SIZE + payload_size);
    *size = MCM_HEADER_SIZE + payload_size;
    return 0;
}
