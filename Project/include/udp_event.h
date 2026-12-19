#ifndef MCM_UDP_EVENT_H
#define MCM_UDP_EVENT_H
#include <stddef.h>
#include <stdint.h>
#include "market.h"
/* Host values only. See src/common/udp_event.c for the wire format. No struct is sent. */
#define MCM_UDP_EVENT_PORT 24021u
#define MCM_UDP_EVENT_VERSION 1u
#define MCM_UDP_EVENT_SIZE 100u
#define MCM_UDP_EVENT_CRC_OFFSET 96u
#define MCM_UDP_RECV_CAPACITY (MCM_UDP_EVENT_SIZE + 1u)
enum { MCM_EVENT_NEW_ITEM = 1, MCM_EVENT_RESERVED = 2, MCM_EVENT_COMPLETED = 3 };
typedef struct {
    uint8_t type;
    uint32_t event_id, item_id, trade_id, seller_id, buyer_id, price_cents;
    char title[MCM_ITEM_TITLE_SIZE];
} mcm_udp_event;
typedef enum {
    MCM_UDP_OK = 0, MCM_UDP_ARGUMENT = -1, MCM_UDP_LENGTH = -2,
    MCM_UDP_MAGIC = -3, MCM_UDP_VERSION = -4, MCM_UDP_TYPE = -5,
    MCM_UDP_CHECKSUM = -6, MCM_UDP_FIELDS = -7
} mcm_udp_result;
/* Pointers required, objects disjoint; no allocation; failure changes no output.
 * Decode requires exactly 100 bytes. Encode writes 100 bytes, capacity >= 100.
 * Validation order: arguments, actual length, magic, version, type, declared length, CRC, fields.
 * Encode: arguments, capacity, type, fields. UTF-8 validated by the item codec. */
mcm_udp_result mcm_udp_encode(const mcm_udp_event *event, uint8_t *wire, size_t capacity);
mcm_udp_result mcm_udp_decode(const uint8_t *wire, size_t length, mcm_udp_event *event);
const char *mcm_udp_type_name(uint8_t type); /* UNKNOWN for other values */
const char *mcm_udp_result_name(mcm_udp_result result); /* UNKNOWN for other values */
/* IEEE CRC32 (same as zlib.crc32); bytes required unless length == 0. */
uint32_t mcm_udp_crc32(const uint8_t *bytes, size_t length);
/* Strict ASCII decimal 1..65535, no sign/space; output unchanged on failure. */
int mcm_udp_parse_port(const char *text, uint16_t *port);
#endif
