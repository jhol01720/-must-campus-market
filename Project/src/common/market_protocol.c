/* Market messages use an explicit wire layout, bounded UTF-8 and transactional outputs. */
#include "protocol.h"
#include <string.h>

static uint16_t get16(const uint8_t *p) {
    return (uint16_t)((uint16_t)p[0] << 8 | p[1]);
}
static uint32_t get32(const uint8_t *p) {
    return (uint32_t)p[0] << 24 | (uint32_t)p[1] << 16 |
           (uint32_t)p[2] << 8 | p[3];
}
static void put16(uint8_t *p, uint16_t v) { p[0] = (uint8_t)(v >> 8); p[1] = (uint8_t)v; }
static void put32(uint8_t *p, uint32_t v) {
    p[0] = (uint8_t)(v >> 24); p[1] = (uint8_t)(v >> 16);
    p[2] = (uint8_t)(v >> 8); p[3] = (uint8_t)v;
}
static int overlaps(const void *a, size_t an, const void *b, size_t bn) {
    uintptr_t x = (uintptr_t)a, y = (uintptr_t)b;
    return an && bn && (x >= y ? x - y < bn : y - x < an);
}
static int price(uint32_t p) { return p >= MCM_PRICE_MIN_CENTS && p <= MCM_PRICE_MAX_CENTS; }
static int limit(uint16_t n) { return n >= 1 && n <= MCM_PAGE_LIMIT; }

enum { TEXT_OPTIONAL, TEXT_TITLE, TEXT_NONBLANK };

static int unicode_space(uint32_t cp) {
    /* ASCII/C1 controls are rejected separately during decoding. */
    return cp==0x20 || cp==0xa0 || cp==0x1680 || (cp>=0x2000 && cp<=0x200a) ||
           cp==0x2028 || cp==0x2029 || cp==0x202f || cp==0x205f || cp==0x3000;
}

/* Reject noncanonical UTF-8, controls, missing NUL and nonzero padding.
 * A required title must contain something besides U+0020/U+3000. */
static int text_field(const char *field, size_t cap, int required) {
    const uint8_t *s = (const uint8_t *)field;
    size_t len = 0, i = 0;
    int visible = 0;
    while (len < cap && s[len]) len++;
    if (len == cap) return 0;
    for (size_t j = len; j < cap; j++) if (s[j]) return 0;
    while (i < len) {
        uint32_t cp, min;
        unsigned extra;
        uint8_t c = s[i++];
        if (c < 0x80) { cp = c; extra = 0; min = 0; }
        else if (c >= 0xc2 && c <= 0xdf) { cp = c & 0x1fu; extra = 1; min = 0x80; }
        else if (c >= 0xe0 && c <= 0xef) { cp = c & 0x0fu; extra = 2; min = 0x800; }
        else if (c >= 0xf0 && c <= 0xf4) { cp = c & 7u; extra = 3; min = 0x10000; }
        else return 0;
        if (len - i < extra) return 0;
        for (unsigned j = 0; j < extra; j++) {
            if ((s[i] & 0xc0u) != 0x80u) return 0;
            cp = (cp << 6) | (s[i++] & 0x3fu);
        }
        if (cp < min || cp > 0x10ffff || (cp >= 0xd800 && cp <= 0xdfff) ||
            cp <= 0x1f || (cp >= 0x7f && cp <= 0x9f)) return 0;
        if (required == TEXT_NONBLANK) {
            if (cp==0x2028 || cp==0x2029) return 0; /* Unicode line/paragraph separators. */
            if (!unicode_space(cp)) visible=1;
        } else if (cp != 0x20 && cp != 0x3000) visible=1;
    }
    return !required || visible;
}

int mcm_valid_optional_text(const uint8_t *wire, size_t width) {
    return text_field((const char *)wire,width,0);
}

int mcm_nonblank_single_line(const uint8_t *wire, size_t width) {
    return text_field((const char *)wire,width,TEXT_NONBLANK);
}

static int valid_post_item_request(const mcm_post_item_request *v) {
    return price(v->price_cents) && text_field(v->title, sizeof v->title, 1) &&
           text_field(v->description, sizeof v->description, 0);
}
static void pack_post_item_request(const mcm_post_item_request *v, uint8_t *p) {
    memcpy(p, v->title, 64); memcpy(p + 64, v->description, 256); put32(p + 320, v->price_cents);
}
static int unpack_post_item_request(const uint8_t *p, mcm_post_item_request *v) {
    memcpy(v->title, p, 64); memcpy(v->description, p + 64, 256); v->price_cents = get32(p + 320); return 1;
}
static int valid_list_items_request(const mcm_list_items_request *v) {
    return limit(v->limit) && v->state_filter <= MCM_ITEM_COMPLETED;
}
static void pack_list_items_request(const mcm_list_items_request *v, uint8_t *p) {
    put32(p, v->after_id); put16(p + 4, v->limit); p[6] = v->state_filter;
}
static int unpack_list_items_request(const uint8_t *p, mcm_list_items_request *v) {
    v->after_id = get32(p); v->limit = get16(p + 4); v->state_filter = p[6]; return p[7] == 0;
}
static int valid_make_offer_request(const mcm_make_offer_request *v) { return v->item_id && price(v->price_cents); }
static void pack_make_offer_request(const mcm_make_offer_request *v, uint8_t *p) { put32(p, v->item_id); put32(p + 4, v->price_cents); }
static int unpack_make_offer_request(const uint8_t *p, mcm_make_offer_request *v) { v->item_id = get32(p); v->price_cents = get32(p + 4); return 1; }
static int valid_offer_id_request(const mcm_offer_id_request *v) { return v->offer_id != 0; }
static void pack_offer_id_request(const mcm_offer_id_request *v, uint8_t *p) { put32(p, v->offer_id); }
static int unpack_offer_id_request(const uint8_t *p, mcm_offer_id_request *v) { v->offer_id = get32(p); return 1; }
static int valid_trade_id_request(const mcm_trade_id_request *v) { return v->trade_id != 0; }
static void pack_trade_id_request(const mcm_trade_id_request *v, uint8_t *p) { put32(p, v->trade_id); }
static int unpack_trade_id_request(const uint8_t *p, mcm_trade_id_request *v) { v->trade_id = get32(p); return 1; }
static int valid_list_offers_request(const mcm_list_offers_request *v) {
    return limit(v->limit) && v->scope <= 1 && v->state_filter <= MCM_OFFER_INVALIDATED;
}
static void pack_list_offers_request(const mcm_list_offers_request *v, uint8_t *p) {
    put32(p, v->item_id); p[4] = v->scope; p[5] = v->state_filter;
    put16(p + 6, v->limit); put32(p + 8, v->after_id);
}
static int unpack_list_offers_request(const uint8_t *p, mcm_list_offers_request *v) {
    v->item_id = get32(p); v->scope = p[4]; v->state_filter = p[5];
    v->limit = get16(p + 6); v->after_id = get32(p + 8); return 1;
}
static int valid_list_trades_request(const mcm_list_trades_request *v) {
    return limit(v->limit) && v->role_filter <= 2 &&
        (v->state_filter == 0 || v->state_filter == 2 || v->state_filter == 3);
}
static void pack_list_trades_request(const mcm_list_trades_request *v, uint8_t *p) {
    put32(p, v->item_id); p[4] = v->role_filter; p[5] = v->state_filter;
    put16(p + 6, v->limit); put32(p + 8, v->after_id);
}
static int unpack_list_trades_request(const uint8_t *p, mcm_list_trades_request *v) {
    v->item_id = get32(p); v->role_filter = p[4]; v->state_filter = p[5];
    v->limit = get16(p + 6); v->after_id = get32(p + 8); return 1;
}
static int valid_ext_item(const mcm_item *v) {
    return v->item_id && v->seller_id && v->price_cents <= MCM_PRICE_MAX_CENTS &&
        (!v->expected_max_cents || (price(v->price_cents) &&
         v->price_cents <= v->expected_max_cents && price(v->expected_max_cents))) &&
        v->state >= 1 && v->state <= MCM_ITEM_OFF_SHELF && text_field(v->title, sizeof v->title, 1) &&
        text_field(v->description, sizeof v->description, 0);
}
static int valid_item(const mcm_item *v) {
    return v->price_cents && !v->expected_max_cents && v->state<=MCM_ITEM_COMPLETED && valid_ext_item(v);
}
static void pack_item(const mcm_item *v, uint8_t *p) {
    put32(p, v->item_id); put32(p + 4, v->seller_id); put32(p + 8, v->price_cents);
    /* The extended item uses the three v1 padding bytes (max 9,999,999 cents). */
    p[13] = (uint8_t)(v->expected_max_cents >> 16);
    p[14] = (uint8_t)(v->expected_max_cents >> 8);
    p[15] = (uint8_t)v->expected_max_cents;
    p[12] = v->state; memcpy(p + 16, v->title, 64); memcpy(p + 80, v->description, 256);
}
static int unpack_item(const uint8_t *p, mcm_item *v) {
    v->item_id = get32(p); v->seller_id = get32(p + 4); v->price_cents = get32(p + 8);
    v->state = p[12]; memcpy(v->title, p + 16, 64); memcpy(v->description, p + 80, 256);
    v->expected_max_cents = ((uint32_t)p[13]<<16) | ((uint32_t)p[14]<<8) | p[15];
    return 1;
}
static int valid_ext_offer(const mcm_offer *v) {
    int valid_amount = v->state == MCM_OFFER_INQUIRY ? v->price_cents == 0 :
        price(v->price_cents) || (v->price_cents == 0 && v->state == MCM_OFFER_INVALIDATED);
    return v->offer_id && v->item_id && v->buyer_id && valid_amount &&
        v->state >= 1 && v->state <= MCM_OFFER_INQUIRY && ((v->state == 2) == (v->trade_id != 0));
}
static int valid_offer(const mcm_offer *v) {
    return v->price_cents && v->state<=MCM_OFFER_INVALIDATED && valid_ext_offer(v);
}
static void pack_offer(const mcm_offer *v, uint8_t *p) {
    put32(p, v->offer_id); put32(p + 4, v->item_id); put32(p + 8, v->buyer_id);
    put32(p + 12, v->price_cents); put32(p + 16, v->trade_id); p[20] = v->state;
}
static int unpack_offer(const uint8_t *p, mcm_offer *v) {
    v->offer_id = get32(p); v->item_id = get32(p + 4); v->buyer_id = get32(p + 8);
    v->price_cents = get32(p + 12); v->trade_id = get32(p + 16); v->state = p[20];
    return !(p[21] || p[22] || p[23]);
}
static int valid_ext_trade(const mcm_trade *v) {
    return v->trade_id && v->item_id && v->offer_id && v->seller_id && v->buyer_id &&
        v->seller_id != v->buyer_id && price(v->price_cents) &&
        (v->state == 2 || v->state == 3 ||
         (v->state == MCM_TRADE_CANCELLED && !v->seller_confirmed && !v->buyer_confirmed)) && v->seller_confirmed <= 1 && v->buyer_confirmed <= 1 &&
        ((v->state == 3) == (v->seller_confirmed && v->buyer_confirmed));
}
static int valid_trade(const mcm_trade *v) {
    return v->state!=MCM_TRADE_CANCELLED && valid_ext_trade(v);
}
static void pack_trade(const mcm_trade *v, uint8_t *p) {
    put32(p, v->trade_id); put32(p + 4, v->item_id); put32(p + 8, v->offer_id);
    put32(p + 12, v->seller_id); put32(p + 16, v->buyer_id); put32(p + 20, v->price_cents);
    p[24] = v->state; p[25] = v->seller_confirmed; p[26] = v->buyer_confirmed;
}
static int unpack_trade(const uint8_t *p, mcm_trade *v) {
    v->trade_id = get32(p); v->item_id = get32(p + 4); v->offer_id = get32(p + 8);
    v->seller_id = get32(p + 12); v->buyer_id = get32(p + 16); v->price_cents = get32(p + 20);
    v->state = p[24]; v->seller_confirmed = p[25]; v->buyer_confirmed = p[26]; return p[27] == 0;
}

/* Shared commit-on-success mechanics; layout/validation stay explicit above. */
#define FIXED_CODEC_IMPL(codec, name, length) \
mcm_codec_result mcm_encode_##codec(const mcm_##name *v, uint8_t *wire, size_t cap) { \
    uint8_t tmp[length] = {0}; \
    if (!v || !wire) return MCM_CODEC_INVALID_ARGUMENT; \
    if (overlaps(v, sizeof *v, wire, cap)) return MCM_CODEC_INVALID_ARGUMENT; \
    if (cap < length) return MCM_CODEC_BUFFER_TOO_SMALL; \
    if (!valid_##codec(v)) return MCM_CODEC_INVALID_PAYLOAD; \
    pack_##name(v, tmp); memcpy(wire, tmp, length); return MCM_CODEC_OK; \
} \
mcm_codec_result mcm_decode_##codec(const uint8_t *wire, size_t size, mcm_##name *out) { \
    mcm_##name tmp; \
    if (!wire || !out) return MCM_CODEC_INVALID_ARGUMENT; \
    if (overlaps(wire, size, out, sizeof *out)) return MCM_CODEC_INVALID_ARGUMENT; \
    if (size != length) return MCM_CODEC_INVALID_PAYLOAD; \
    memset(&tmp, 0, sizeof tmp); \
    if (!unpack_##name(wire, &tmp) || !valid_##codec(&tmp)) return MCM_CODEC_INVALID_PAYLOAD; \
    *out = tmp; return MCM_CODEC_OK; \
}
#define FIXED_CODEC(name, length) FIXED_CODEC_IMPL(name, name, length)
FIXED_CODEC(post_item_request, MCM_POST_ITEM_REQUEST_SIZE)
FIXED_CODEC(list_items_request, MCM_LIST_ITEMS_REQUEST_SIZE)
FIXED_CODEC(make_offer_request, MCM_MAKE_OFFER_REQUEST_SIZE)
FIXED_CODEC(offer_id_request, MCM_OFFER_ID_REQUEST_SIZE)
FIXED_CODEC(trade_id_request, MCM_TRADE_ID_REQUEST_SIZE)
FIXED_CODEC(list_offers_request, MCM_LIST_OFFERS_REQUEST_SIZE)
FIXED_CODEC(list_trades_request, MCM_LIST_TRADES_REQUEST_SIZE)
FIXED_CODEC(item, MCM_ITEM_WIRE_SIZE)
FIXED_CODEC(offer, MCM_OFFER_WIRE_SIZE)
FIXED_CODEC(trade, MCM_TRADE_WIRE_SIZE)
FIXED_CODEC_IMPL(ext_item, item, MCM_ITEM_WIRE_SIZE)
FIXED_CODEC_IMPL(ext_offer, offer, MCM_OFFER_WIRE_SIZE)
FIXED_CODEC_IMPL(ext_trade, trade, MCM_TRADE_WIRE_SIZE)
#undef FIXED_CODEC_IMPL
#undef FIXED_CODEC

#define PAGE_CODEC_IMPL(codec, name, length, id) \
mcm_codec_result mcm_encode_##codec##_page(const mcm_##name##_page *v, \
    uint8_t *wire, size_t cap, size_t *out_size) { \
    uint8_t tmp[MCM_PAGE_PREFIX_SIZE + MCM_PAGE_LIMIT * length] = {0}; \
    uint32_t last = 0; size_t size; \
    if (!v || !wire || !out_size) return MCM_CODEC_INVALID_ARGUMENT; \
    if (overlaps(v, sizeof *v, wire, cap) || overlaps(v, sizeof *v, out_size, sizeof *out_size) || \
        overlaps(wire, cap, out_size, sizeof *out_size)) return MCM_CODEC_INVALID_ARGUMENT; \
    if (v->count > MCM_PAGE_LIMIT) return MCM_CODEC_INVALID_PAYLOAD; \
    size = MCM_PAGE_PREFIX_SIZE + v->count * length; \
    if (cap < size) return MCM_CODEC_BUFFER_TOO_SMALL; \
    for (unsigned i = 0; i < v->count; i++) { \
        if (!valid_##codec(&v->records[i]) || v->records[i].id <= last) return MCM_CODEC_INVALID_PAYLOAD; \
        last = v->records[i].id; pack_##name(&v->records[i], tmp + 8 + i * length); \
    } \
    if (v->next_after_id && (!v->count || v->next_after_id != last)) return MCM_CODEC_INVALID_PAYLOAD; \
    put32(tmp, v->next_after_id); put16(tmp + 4, v->count); \
    memcpy(wire, tmp, size); *out_size = size; return MCM_CODEC_OK; \
} \
mcm_codec_result mcm_decode_##codec##_page(const uint8_t *wire, size_t size, mcm_##name##_page *out) { \
    mcm_##name##_page tmp; uint32_t last = 0; \
    if (!wire || !out) return MCM_CODEC_INVALID_ARGUMENT; \
    if (overlaps(wire, size, out, sizeof *out)) return MCM_CODEC_INVALID_ARGUMENT; \
    if (size < 8) return MCM_CODEC_INVALID_PAYLOAD; \
    memset(&tmp, 0, sizeof tmp); tmp.next_after_id = get32(wire); tmp.count = get16(wire + 4); \
    if (tmp.count > MCM_PAGE_LIMIT || wire[6] || wire[7] || size != 8 + tmp.count * length) return MCM_CODEC_INVALID_PAYLOAD; \
    for (unsigned i = 0; i < tmp.count; i++) { \
        if (!unpack_##name(wire + 8 + i * length, &tmp.records[i]) || \
            !valid_##codec(&tmp.records[i]) || tmp.records[i].id <= last) return MCM_CODEC_INVALID_PAYLOAD; \
        last = tmp.records[i].id; \
    } \
    if (tmp.next_after_id && (!tmp.count || tmp.next_after_id != last)) return MCM_CODEC_INVALID_PAYLOAD; \
    *out = tmp; return MCM_CODEC_OK; \
}
#define PAGE_CODEC(name, length, id) PAGE_CODEC_IMPL(name, name, length, id)
PAGE_CODEC(item, MCM_ITEM_WIRE_SIZE, item_id)
PAGE_CODEC(offer, MCM_OFFER_WIRE_SIZE, offer_id)
PAGE_CODEC(trade, MCM_TRADE_WIRE_SIZE, trade_id)
PAGE_CODEC_IMPL(ext_offer, offer, MCM_OFFER_WIRE_SIZE, offer_id)
PAGE_CODEC_IMPL(ext_trade, trade, MCM_TRADE_WIRE_SIZE, trade_id)
#undef PAGE_CODEC_IMPL
#undef PAGE_CODEC
