#include "udp_event.h"
#include "protocol.h"
#include <string.h>

static uint32_t get32(const uint8_t *p) {
    return (uint32_t)p[0] << 24 | (uint32_t)p[1] << 16 | (uint32_t)p[2] << 8 | p[3];
}
static void put32(uint8_t *p, uint32_t v) {
    p[0] = (uint8_t)(v >> 24); p[1] = (uint8_t)(v >> 16);
    p[2] = (uint8_t)(v >> 8); p[3] = (uint8_t)v;
}
static int overlaps(const void *a, size_t an, const void *b, size_t bn) {
    uintptr_t x = (uintptr_t)a, y = (uintptr_t)b;
    return an && bn && (x >= y ? x-y < bn : y-x < an);
}
uint32_t mcm_udp_crc32(const uint8_t *p, size_t n) {
    uint32_t crc = UINT32_C(0xffffffff);
    for (size_t i = 0; i < n; ++i) {
        crc ^= p[i];
        for (unsigned j = 0; j < 8; ++j)
            crc = (crc >> 1) ^ ((crc & 1) ? UINT32_C(0xedb88320) : 0);
    }
    return crc ^ UINT32_C(0xffffffff);
}
const char *mcm_udp_type_name(uint8_t type) {
    switch (type) {
    case MCM_EVENT_NEW_ITEM: return "NEW_ITEM";
    case MCM_EVENT_RESERVED: return "RESERVED";
    case MCM_EVENT_COMPLETED: return "COMPLETED";
    default: return "UNKNOWN";
    }
}
const char *mcm_udp_result_name(mcm_udp_result r) {
    switch (r) {
    case MCM_UDP_OK: return "OK";
    case MCM_UDP_ARGUMENT: return "ARGUMENT";
    case MCM_UDP_LENGTH: return "LENGTH";
    case MCM_UDP_MAGIC: return "MAGIC";
    case MCM_UDP_VERSION: return "VERSION";
    case MCM_UDP_TYPE: return "TYPE";
    case MCM_UDP_CHECKSUM: return "CHECKSUM";
    case MCM_UDP_FIELDS: return "FIELDS";
    default: return "UNKNOWN";
    }
}
static mcm_udp_result valid(const mcm_udp_event *e) {
    mcm_item item = {0};
    uint8_t check[MCM_ITEM_WIRE_SIZE];
    if (e->type < 1 || e->type > 3) return MCM_UDP_TYPE;
    if (!e->event_id) return MCM_UDP_FIELDS;
    if (e->type == MCM_EVENT_NEW_ITEM) {
        if (e->trade_id || e->buyer_id) return MCM_UDP_FIELDS;
    } else if (!e->trade_id || !e->buyer_id || e->buyer_id == e->seller_id) {
        return MCM_UDP_FIELDS;
    }
    item.item_id = e->item_id; item.seller_id = e->seller_id;
    item.price_cents = e->price_cents; item.state = e->type;
    memcpy(item.title, e->title, sizeof item.title);
    return mcm_encode_item(&item, check, sizeof check) == MCM_CODEC_OK ? MCM_UDP_OK : MCM_UDP_FIELDS;
}
mcm_udp_result mcm_udp_encode(const mcm_udp_event *e, uint8_t *w, size_t cap) {
    uint8_t tmp[MCM_UDP_EVENT_SIZE] = {0};
    mcm_udp_result r;
    if (!e || !w || overlaps(e, sizeof *e, w, cap)) return MCM_UDP_ARGUMENT;
    if (cap < sizeof tmp) return MCM_UDP_LENGTH;
    r = valid(e);
    if (r != MCM_UDP_OK) return r;
    memcpy(tmp, "MCU3", 4); tmp[4] = MCM_UDP_EVENT_VERSION; tmp[5] = e->type;
    tmp[7] = MCM_UDP_EVENT_SIZE;
    put32(tmp+8, e->event_id); put32(tmp+12, e->item_id); put32(tmp+16, e->trade_id);
    put32(tmp+20, e->seller_id); put32(tmp+24, e->buyer_id); put32(tmp+28, e->price_cents);
    memcpy(tmp+32, e->title, sizeof e->title);
    put32(tmp+96, mcm_udp_crc32(tmp, 96));
    memcpy(w, tmp, sizeof tmp);
    return MCM_UDP_OK;
}
mcm_udp_result mcm_udp_decode(const uint8_t *w, size_t n, mcm_udp_event *e) {
    mcm_udp_event tmp = {0};
    mcm_udp_result r;
    if (!w || !e || overlaps(w, n, e, sizeof *e)) return MCM_UDP_ARGUMENT;
    if (n != MCM_UDP_EVENT_SIZE) return MCM_UDP_LENGTH;
    if (memcmp(w, "MCU3", 4)) return MCM_UDP_MAGIC;
    if (w[4] != MCM_UDP_EVENT_VERSION) return MCM_UDP_VERSION;
    if (w[5] < 1 || w[5] > 3) return MCM_UDP_TYPE;
    if (w[6] || w[7] != MCM_UDP_EVENT_SIZE) return MCM_UDP_LENGTH;
    if (get32(w+96) != mcm_udp_crc32(w, 96)) return MCM_UDP_CHECKSUM;
    tmp.type = w[5]; tmp.event_id = get32(w+8); tmp.item_id = get32(w+12);
    tmp.trade_id = get32(w+16); tmp.seller_id = get32(w+20);
    tmp.buyer_id = get32(w+24); tmp.price_cents = get32(w+28);
    memcpy(tmp.title, w+32, sizeof tmp.title);
    r = valid(&tmp);
    if (r != MCM_UDP_OK) return r;
    *e = tmp;
    return MCM_UDP_OK;
}
int mcm_udp_parse_port(const char *s, uint16_t *port) {
    unsigned value = 0;
    if (!s || !port || !*s) return -1;
    for (; *s; ++s) {
        if (*s < '0' || *s > '9') return -1;
        value = value * 10u + (unsigned)(*s - '0');
        if (value > 65535u) return -1;
    }
    if (!value) return -1;
    *port = (uint16_t)value;
    return 0;
}
