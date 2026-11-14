#ifndef MCM_PROTOCOL_H
#define MCM_PROTOCOL_H

/* v1 candidate, 2026-11-10. See docs/protocol.md and docs/references.md.
 * Structs are host-side values. NEVER send sizeof(struct) bytes.
 * Wire integers are big-endian; codecs are implemented in src/common/protocol.c.
 */
#include <stddef.h>
#include <stdint.h>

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

#endif /* MCM_PROTOCOL_H */
