/* TEST SUBSTITUTE ONLY. Implements only the six calls B needs, from protocol.h.
 * Not A's codec, not a public implementation, never linked by `make server`.
 * Network tests independently use Python struct and the checked-in golden bytes.
 */
#include "protocol.h"
#include <string.h>

static uint32_t read_be(const uint8_t *p, size_t size)
{
    uint32_t value = 0;
    size_t i;
    for (i = 0; i < size; ++i)
        value = (value << 8) | p[i];
    return value;
}

static void write_be(uint8_t *p, uint32_t value, size_t size)
{
    while (size != 0) {
        p[--size] = (uint8_t)value;
        value >>= 8;
    }
}

mcm_codec_result mcm_decode_header(const uint8_t *wire, size_t size, mcm_header *out)
{
    mcm_header h;
    if (wire == NULL || out == NULL)
        return MCM_CODEC_INVALID_ARGUMENT;
    if (size < MCM_HEADER_SIZE)
        return MCM_CODEC_BUFFER_TOO_SMALL;
    h.magic = read_be(wire + MCM_OFFSET_MAGIC, 4);
    h.version = wire[MCM_OFFSET_VERSION];
    h.message_type = wire[MCM_OFFSET_MESSAGE_TYPE];
    h.flags = (uint16_t)read_be(wire + MCM_OFFSET_FLAGS, 2);
    h.request_id = read_be(wire + MCM_OFFSET_REQUEST_ID, 4);
    h.payload_length = read_be(wire + MCM_OFFSET_PAYLOAD_LENGTH, 4);
    *out = h;
    return MCM_CODEC_OK;
}

mcm_codec_result mcm_validate_header(const mcm_header *h)
{
    if (h == NULL)
        return MCM_CODEC_INVALID_ARGUMENT;
    if (h->magic != MCM_PROTOCOL_MAGIC || h->version != MCM_PROTOCOL_VERSION ||
        h->request_id == 0 || h->payload_length > MCM_MAX_PAYLOAD_SIZE ||
        (h->flags != MCM_FLAGS_REQUEST && h->flags != MCM_FLAGS_SUCCESS &&
         h->flags != MCM_FLAGS_FAILURE))
        return MCM_CODEC_INVALID_HEADER;
    return MCM_CODEC_OK;
}

mcm_codec_result mcm_encode_header(const mcm_header *h, uint8_t *wire, size_t size)
{
    mcm_codec_result rc;
    if (wire == NULL || h == NULL)
        return MCM_CODEC_INVALID_ARGUMENT;
    rc = mcm_validate_header(h);
    if (rc != MCM_CODEC_OK)
        return rc;
    if (size < MCM_HEADER_SIZE)
        return MCM_CODEC_BUFFER_TOO_SMALL;
    write_be(wire + MCM_OFFSET_MAGIC, h->magic, 4);
    wire[MCM_OFFSET_VERSION] = h->version;
    wire[MCM_OFFSET_MESSAGE_TYPE] = h->message_type;
    write_be(wire + MCM_OFFSET_FLAGS, h->flags, 2);
    write_be(wire + MCM_OFFSET_REQUEST_ID, h->request_id, 4);
    write_be(wire + MCM_OFFSET_PAYLOAD_LENGTH, h->payload_length, 4);
    return MCM_CODEC_OK;
}

static int field_valid(const uint8_t *p, size_t size, int is_id)
{
    size_t i;
    int terminated = 0;
    if (p[0] == 0)
        return 0;
    for (i = 0; i < size; ++i) {
        unsigned char c = p[i];
        if (c == 0)
            terminated = 1;
        else if (terminated || (is_id ? !((c >= 'a' && c <= 'z') ||
                 (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') ||
                 c == '_' || c == '-') : (c < 0x21 || c > 0x7e)))
            return 0;
    }
    return terminated;
}

mcm_codec_result mcm_decode_login_request(const uint8_t *wire, size_t size,
                                          mcm_login_request *out)
{
    if (wire == NULL || out == NULL)
        return MCM_CODEC_INVALID_ARGUMENT;
    if (size != MCM_LOGIN_REQUEST_SIZE ||
        !field_valid(wire + MCM_LOGIN_OFFSET_STUDENT_ID, MCM_STUDENT_ID_SIZE, 1) ||
        !field_valid(wire + MCM_LOGIN_OFFSET_PASSWORD, MCM_PASSWORD_SIZE, 0))
        return MCM_CODEC_INVALID_PAYLOAD;
    memcpy(out->student_id, wire + MCM_LOGIN_OFFSET_STUDENT_ID, MCM_STUDENT_ID_SIZE);
    memcpy(out->password, wire + MCM_LOGIN_OFFSET_PASSWORD, MCM_PASSWORD_SIZE);
    return MCM_CODEC_OK;
}

mcm_codec_result mcm_encode_login_success(const mcm_login_success *value,
                                          uint8_t *wire, size_t size)
{
    if (value == NULL || wire == NULL)
        return MCM_CODEC_INVALID_ARGUMENT;
    if (value->session_id == 0 || value->user_id == 0)
        return MCM_CODEC_INVALID_PAYLOAD;
    if (size < MCM_LOGIN_SUCCESS_SIZE)
        return MCM_CODEC_BUFFER_TOO_SMALL;
    write_be(wire + MCM_LOGIN_OFFSET_SESSION_ID, value->session_id, 4);
    write_be(wire + MCM_LOGIN_OFFSET_USER_ID, value->user_id, 4);
    return MCM_CODEC_OK;
}

mcm_codec_result mcm_encode_error_response(const mcm_error_response *value,
                                          uint8_t *wire, size_t size, size_t *out_size)
{
    size_t length;
    if (value == NULL || wire == NULL || out_size == NULL)
        return MCM_CODEC_INVALID_ARGUMENT;
    length = MCM_ERROR_PREFIX_SIZE + value->message_length;
    if (size < length)
        return MCM_CODEC_BUFFER_TOO_SMALL;
    /* B supplies only known status codes and literal printable text. */
    write_be(wire + MCM_ERROR_OFFSET_STATUS, value->status_code, 2);
    wire[MCM_ERROR_OFFSET_ORIGINAL_TYPE] = value->original_type;
    wire[MCM_ERROR_OFFSET_MESSAGE_LENGTH] = value->message_length;
    memcpy(wire + MCM_ERROR_OFFSET_MESSAGE, value->message, value->message_length);
    *out_size = length;
    return MCM_CODEC_OK;
}
