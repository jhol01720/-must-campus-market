#ifndef MCM_PROTOCOL_H
#define MCM_PROTOCOL_H

/* Shared definitions for MCM1 messages.
 * Structs are host-side values. NEVER send sizeof(struct) bytes.
 * Wire integers are big-endian; codecs are implemented in src/common/protocol.c.
 */
#include <stddef.h>
#include <stdint.h>
#include "market.h"

#define MCM_PROTOCOL_MAGIC UINT32_C(0x4D434D31)
#define MCM_PROTOCOL_VERSION 1u
#define MCM_TCP_PORT 24020u
#define MCM_UDP_PORT 24021u
#define MCM_HEADER_SIZE 16u
#define MCM_MAX_PAYLOAD_SIZE 4096u
#define MCM_MAX_FRAME_SIZE (MCM_HEADER_SIZE + MCM_MAX_PAYLOAD_SIZE)
#define MCM_OFFSET_MAGIC 0u
#define MCM_OFFSET_VERSION 4u
#define MCM_OFFSET_MESSAGE_TYPE 5u
#define MCM_OFFSET_FLAGS 6u
#define MCM_OFFSET_REQUEST_ID 8u
#define MCM_OFFSET_PAYLOAD_LENGTH 12u

#define MCM_FLAG_RESPONSE UINT16_C(0x0001)
#define MCM_FLAG_ERROR UINT16_C(0x0002)
#define MCM_FLAGS_REQUEST UINT16_C(0x0000)
#define MCM_FLAGS_SUCCESS MCM_FLAG_RESPONSE
#define MCM_FLAGS_FAILURE (MCM_FLAG_RESPONSE | MCM_FLAG_ERROR)

#define MCM_STUDENT_ID_SIZE 16u
#define MCM_PASSWORD_SIZE 32u
#define MCM_STUDENT_ID_MAX_LENGTH (MCM_STUDENT_ID_SIZE - 1u)
#define MCM_PASSWORD_MAX_LENGTH (MCM_PASSWORD_SIZE - 1u)
#define MCM_LOGIN_REQUEST_SIZE 48u
#define MCM_LOGIN_OFFSET_STUDENT_ID 0u
#define MCM_LOGIN_OFFSET_PASSWORD 16u
#define MCM_LOGIN_SUCCESS_SIZE 8u
#define MCM_LOGIN_OFFSET_SESSION_ID 0u
#define MCM_LOGIN_OFFSET_USER_ID 4u

#define MCM_ERROR_PREFIX_SIZE 4u
#define MCM_ERROR_OFFSET_STATUS 0u
#define MCM_ERROR_OFFSET_ORIGINAL_TYPE 2u
#define MCM_ERROR_OFFSET_MESSAGE_LENGTH 3u
#define MCM_ERROR_OFFSET_MESSAGE 4u
#define MCM_ERROR_TEXT_MAX_LENGTH 255u
#define MCM_ERROR_MAX_PAYLOAD_SIZE \
    (MCM_ERROR_PREFIX_SIZE + MCM_ERROR_TEXT_MAX_LENGTH)
#define MCM_REQUEST_CACHE_SIZE 32u
#define MCM_ERROR_DRAIN_TIMEOUT_MS 2000u

typedef enum {
    MCM_MSG_LOGIN = 0x01,
    MCM_MSG_POST_ITEM = 0x10,
    MCM_MSG_LIST_ITEMS = 0x11,
    MCM_MSG_MAKE_OFFER = 0x20,
    MCM_MSG_ACCEPT_OFFER = 0x21,
    MCM_MSG_REJECT_OFFER = 0x22,
    MCM_MSG_CONFIRM_TRADE = 0x23,
    MCM_MSG_LIST_OFFERS = 0x24,
    MCM_MSG_LIST_TRADES = 0x25,
    MCM_MSG_ERROR_RESPONSE = 0x7F
} mcm_message_type;

/* 1004-1007 are proposed additions to the original project plan. */
typedef enum {
    MCM_STATUS_INVALID_MESSAGE = 1001,
    MCM_STATUS_UNAUTHORIZED = 1002,
    MCM_STATUS_DUPLICATE_LOGIN = 1003,
    MCM_STATUS_INVALID_CREDENTIALS = 1004,
    MCM_STATUS_ALREADY_AUTHENTICATED = 1005,
    MCM_STATUS_REQUEST_ID_CONFLICT = 1006,
    MCM_STATUS_STALE_REQUEST_ID = 1007,
    MCM_STATUS_NOT_FOUND = 2001,
    MCM_STATUS_INVALID_STATE = 2002,
    MCM_STATUS_ITEM_NOT_AVAILABLE = 2003,
    MCM_STATUS_FORBIDDEN = 2004,
    MCM_STATUS_CONFLICT = 2005,
    MCM_STATUS_RESOURCE_LIMIT = 2006,
    MCM_STATUS_CONTACT_BLOCKED = 2007,
    MCM_STATUS_CONTACT_COOLDOWN = 2008,
    MCM_STATUS_REWRITE = 2009,
    MCM_STATUS_INCIDENT_LIMIT = 2010,
    MCM_STATUS_PAYLOAD_TOO_LARGE = 9001,
    MCM_STATUS_UNSUPPORTED_VERSION = 9002,
    MCM_STATUS_INTERNAL_ERROR = 9999
} mcm_status_code;

typedef struct {
    uint32_t magic;
    uint8_t version;
    uint8_t message_type;
    uint16_t flags;
    uint32_t request_id;
    uint32_t payload_length;
} mcm_header;

/* Zero-initialize the whole value before filling the bounded ASCII fields. */
typedef struct {
    char student_id[MCM_STUDENT_ID_SIZE];
    char password[MCM_PASSWORD_SIZE];
} mcm_login_request;

typedef struct {
    uint32_t session_id;
    uint32_t user_id;
} mcm_login_success;

typedef struct {
    uint16_t status_code;
    uint8_t original_type;
    uint8_t message_length;
    /* Host-only terminator at message[message_length], not sent on wire. */
    char message[MCM_ERROR_TEXT_MAX_LENGTH + 1u];
} mcm_error_response;

/* Local codec results, never transmitted as status_code. */
typedef enum {
    MCM_CODEC_OK = 0,
    MCM_CODEC_INVALID_ARGUMENT = -1,
    MCM_CODEC_BUFFER_TOO_SMALL = -2,
    MCM_CODEC_INVALID_HEADER = -3,
    MCM_CODEC_INVALID_PAYLOAD = -4
} mcm_codec_result;

/* All pointers must be non-NULL, inputs and outputs must not overlap.
 * Failure leaves every output unchanged. No function allocates memory.
 * Implementations live in src/common/protocol.c.
 * decode_header reads the first 16 bytes WITHOUT validating field values.
 * A shorter input returns BUFFER_TOO_SMALL.
 * validate_header checks magic/version, nonzero request_id, payload <= 4096
 * and flags in {0,1,3}. Type and direction are dispatcher's checks.
 * encode_header validates fields and writes exactly 16 bytes.
 */
mcm_codec_result mcm_decode_header(const uint8_t *wire, size_t wire_size,
                                  mcm_header *out);
mcm_codec_result mcm_validate_header(const mcm_header *header);
mcm_codec_result mcm_encode_header(const mcm_header *header,
                                  uint8_t *wire, size_t capacity);

/* Payload-only codecs. Request is 48 bytes, both fields terminated and
 * zero-padded and nonempty. ID uses [A-Za-z0-9_-], password uses ASCII 0x21..0x7E.
 * Success is 8 bytes, session_id and user_id are nonzero.
 * Payload decoders reject incorrect wire_size as INVALID_PAYLOAD.
 */
mcm_codec_result mcm_encode_login_request(const mcm_login_request *value,
                                         uint8_t *wire, size_t capacity);
mcm_codec_result mcm_decode_login_request(const uint8_t *wire, size_t wire_size,
                                         mcm_login_request *out);
mcm_codec_result mcm_encode_login_success(const mcm_login_success *value,
                                         uint8_t *wire, size_t capacity);
mcm_codec_result mcm_decode_login_success(const uint8_t *wire, size_t wire_size,
                                         mcm_login_success *out);

/* Error is 4 + message_length bytes, text uses ASCII 0x20..0x7E.
 * status_code must be one of mcm_status_code. original_type is the raw
 * offending type, including unknown values. Encode requires the host-only
 * terminator; decode supplies it. out_size is required, must not alias value
 * or wire, and is written on success only.
 */
mcm_codec_result mcm_encode_error_response(const mcm_error_response *value,
                                          uint8_t *wire, size_t capacity,
                                          size_t *out_size);
mcm_codec_result mcm_decode_error_response(const uint8_t *wire, size_t wire_size,
                                          mcm_error_response *out);

/* Market payloads. Zero-initialize host values before filling fields.
 * UTF-8 fields are NUL-terminated and zero-padded, with no control characters.
 * All codecs reject overlaps and leave all outputs unchanged on failure.
 * Decoders require exact length; page encoders require a disjoint out_size.
 * Record/page codecs check structural invariants, not server ownership. */
#define MCM_ITEM_WIRE_SIZE 336u
#define MCM_OFFER_WIRE_SIZE 24u
/* Canonical NUL-padded UTF-8, also permitting an empty optional field. */
int mcm_valid_optional_text(const uint8_t *wire, size_t width);
/* Canonical NUL-padded UTF-8 with at least one non-whitespace character. */
int mcm_nonblank_single_line(const uint8_t *wire, size_t width);

#define MCM_TRADE_WIRE_SIZE 28u
#define MCM_PAGE_PREFIX_SIZE 8u
#define MCM_PAGE_LIMIT 10u
#define MCM_POST_ITEM_REQUEST_SIZE 324u
#define MCM_LIST_ITEMS_REQUEST_SIZE 8u
#define MCM_MAKE_OFFER_REQUEST_SIZE 8u
#define MCM_OFFER_ID_REQUEST_SIZE 4u
#define MCM_TRADE_ID_REQUEST_SIZE 4u
#define MCM_LIST_OFFERS_REQUEST_SIZE 12u
#define MCM_LIST_TRADES_REQUEST_SIZE 12u

typedef struct {
    char title[MCM_ITEM_TITLE_SIZE];
    char description[MCM_ITEM_DESCRIPTION_SIZE];
    uint32_t price_cents;
} mcm_post_item_request;
typedef struct {
    uint32_t after_id;
    uint16_t limit;
    uint8_t state_filter;
} mcm_list_items_request;
typedef struct { uint32_t item_id, price_cents; } mcm_make_offer_request;
typedef struct { uint32_t offer_id; } mcm_offer_id_request;
typedef struct { uint32_t trade_id; } mcm_trade_id_request;
typedef struct {
    uint32_t item_id, after_id;
    uint16_t limit;
    uint8_t scope, state_filter;
} mcm_list_offers_request;
typedef struct {
    uint32_t item_id, after_id;
    uint16_t limit;
    uint8_t role_filter, state_filter;
} mcm_list_trades_request;

#define MCM_DECLARE_PAGE(name) \
    typedef struct { uint32_t next_after_id; uint16_t count; \
        mcm_##name records[MCM_PAGE_LIMIT]; } mcm_##name##_page
MCM_DECLARE_PAGE(item);
MCM_DECLARE_PAGE(offer);
MCM_DECLARE_PAGE(trade);
#undef MCM_DECLARE_PAGE

#define MCM_DECLARE_CODEC(name) \
    mcm_codec_result mcm_encode_##name(const mcm_##name *value, \
        uint8_t *wire, size_t capacity); \
    mcm_codec_result mcm_decode_##name(const uint8_t *wire, size_t wire_size, \
        mcm_##name *out)
MCM_DECLARE_CODEC(post_item_request);
MCM_DECLARE_CODEC(list_items_request);
MCM_DECLARE_CODEC(make_offer_request);
MCM_DECLARE_CODEC(offer_id_request);
MCM_DECLARE_CODEC(trade_id_request);
MCM_DECLARE_CODEC(list_offers_request);
MCM_DECLARE_CODEC(list_trades_request);
MCM_DECLARE_CODEC(item);
MCM_DECLARE_CODEC(offer);
MCM_DECLARE_CODEC(trade);
typedef mcm_item mcm_ext_item;
MCM_DECLARE_CODEC(ext_item);
typedef mcm_offer mcm_ext_offer;
MCM_DECLARE_CODEC(ext_offer);
typedef mcm_trade mcm_ext_trade;
MCM_DECLARE_CODEC(ext_trade);
#undef MCM_DECLARE_CODEC

#define MCM_DECLARE_PAGE_CODEC(name) \
    mcm_codec_result mcm_encode_##name##_page(const mcm_##name##_page *value, \
        uint8_t *wire, size_t capacity, size_t *out_size); \
    mcm_codec_result mcm_decode_##name##_page(const uint8_t *wire, size_t wire_size, \
        mcm_##name##_page *out)
MCM_DECLARE_PAGE_CODEC(item);
MCM_DECLARE_PAGE_CODEC(offer);
MCM_DECLARE_PAGE_CODEC(trade);
typedef mcm_offer_page mcm_ext_offer_page;
MCM_DECLARE_PAGE_CODEC(ext_offer);
typedef mcm_trade_page mcm_ext_trade_page;
MCM_DECLARE_PAGE_CODEC(ext_trade);
#undef MCM_DECLARE_PAGE_CODEC

#endif /* MCM_PROTOCOL_H */
