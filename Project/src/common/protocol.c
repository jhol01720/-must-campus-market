/* src/common/protocol.c — MUST Campus Market 公共协议编解码
 *
 * 严格遵循 include/protocol.h 的声明与注释约定：
 *   - 线上整数全部大端，按 MCM_OFFSET_* 固定偏移手工读写，绝不 memcpy 结构体。
 *   - decode_header 只读 16 字节、不做语义校验；validate_header 只做语义。
 *   - 任何失败路径都不修改任何输出对象；容量不足一个字节都不写。
 *   - 输入与输出重叠（同一块 buffer 就地编解码）一律 INVALID_ARGUMENT。
 *   - 不分配内存，不依赖 socket 库（put/get 手写，便于纯单测）。
 *
 * 参考：Beej's Guide 7.4/7.5/7.6（短发送、序列化、消息边界）；
 *      BaseMax/c-tcp-chat @573fbdf 的 protocol.h 常量集中组织方式
 *      （但本项目不用 packed 结构体上线，见 README.md）。
 */

#include "protocol.h"

#include <stdint.h>
#include <string.h>

/* ------------------------------------------------------------------ */
/* 内部 helper                                                         */
/* ------------------------------------------------------------------ */

static void mcm__put16(uint8_t *p, uint16_t v) {
    p[0] = (uint8_t)(v >> 8);
    p[1] = (uint8_t)(v & 0xFFu);
}

static void mcm__put32(uint8_t *p, uint32_t v) {
    p[0] = (uint8_t)(v >> 24);
    p[1] = (uint8_t)(v >> 16);
    p[2] = (uint8_t)(v >> 8);
    p[3] = (uint8_t)(v & 0xFFu);
}

static uint16_t mcm__get16(const uint8_t *p) {
    return (uint16_t)(((uint16_t)p[0] << 8) | (uint16_t)p[1]);
}

static uint32_t mcm__get32(const uint8_t *p) {
    return ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) |
           ((uint32_t)p[2] << 8) | (uint32_t)p[3];
}

/* 两段内存是否可能重叠。任一段长度为 0 或任一指针为 NULL 视为不重叠，
 * 由调用方的 NULL 检查另行拦截。 */
static int mcm__overlaps(const void *a, size_t na, const void *b, size_t nb) {
    uintptr_t A, B;
    if (a == NULL || b == NULL || na == 0u || nb == 0u) return 0;
    /* 用地址差比较，避免计算区间终点时 uintptr_t 加法回绕。 */
    A = (uintptr_t)a;
    B = (uintptr_t)b;
    return A >= B ? A - B < nb : B - A < na;
}

/* 定长 ASCII 字段校验：
 *   1) 登录字段非空，且必须存在结尾 '\0'
 *   2) 每个有效字符必须落在 [lo,hi]
 *   3) 第一个 '\0' 之后必须全部为 0（禁止非法零填充）
 * 返回 MCM_CODEC_OK 或 MCM_CODEC_INVALID_PAYLOAD。 */
static mcm_codec_result mcm__check_field(const char *f, size_t cap,
                                         uint8_t lo, uint8_t hi) {
    size_t n, i;
    if (f == NULL) return MCM_CODEC_INVALID_ARGUMENT;
    n = 0u;
    while (n < cap && f[n] != '\0') n++;
    if (n == 0u || n == cap) return MCM_CODEC_INVALID_PAYLOAD;
    for (i = 0u; i < n; i++) {
        uint8_t c = (uint8_t)f[i];
        if (c < lo || c > hi) return MCM_CODEC_INVALID_PAYLOAD;
    }
    for (i = n + 1u; i < cap; i++) {
        if (f[i] != '\0') return MCM_CODEC_INVALID_PAYLOAD;  /* 非法零填充 */
    }
    return MCM_CODEC_OK;
}

static int mcm__status_is_known(uint16_t code) {
    switch ((mcm_status_code)code) {
    case MCM_STATUS_INVALID_MESSAGE:
    case MCM_STATUS_UNAUTHORIZED:
    case MCM_STATUS_DUPLICATE_LOGIN:
    case MCM_STATUS_INVALID_CREDENTIALS:
    case MCM_STATUS_ALREADY_AUTHENTICATED:
    case MCM_STATUS_REQUEST_ID_CONFLICT:
    case MCM_STATUS_STALE_REQUEST_ID:
    case MCM_STATUS_NOT_FOUND:
    case MCM_STATUS_INVALID_STATE:
    case MCM_STATUS_ITEM_NOT_AVAILABLE:
    case MCM_STATUS_FORBIDDEN:
    case MCM_STATUS_CONFLICT:
    case MCM_STATUS_INCIDENT_LIMIT:
    case MCM_STATUS_RESOURCE_LIMIT:
    case MCM_STATUS_CONTACT_BLOCKED:
    case MCM_STATUS_CONTACT_COOLDOWN:
    case MCM_STATUS_REWRITE:
    case MCM_STATUS_PAYLOAD_TOO_LARGE:
    case MCM_STATUS_UNSUPPORTED_VERSION:
    case MCM_STATUS_INTERNAL_ERROR:
        return 1;
    default:
        return 0;
    }
}

/* ------------------------------------------------------------------ */
/* 头部三层：decode（只看长度） / validate（只看语义） / encode        */
/* ------------------------------------------------------------------ */

mcm_codec_result mcm_decode_header(const uint8_t *wire, size_t wire_size,
                                   mcm_header *out) {
    mcm_header h;
    if (wire == NULL || out == NULL) return MCM_CODEC_INVALID_ARGUMENT;
    if (wire_size < MCM_HEADER_SIZE) return MCM_CODEC_BUFFER_TOO_SMALL;
    if (mcm__overlaps(wire, wire_size, out, sizeof h))
        return MCM_CODEC_INVALID_ARGUMENT;

    memset(&h, 0, sizeof h);
    h.magic          = mcm__get32(wire + MCM_OFFSET_MAGIC);
    h.version        = wire[MCM_OFFSET_VERSION];
    h.message_type   = wire[MCM_OFFSET_MESSAGE_TYPE];
    h.flags          = mcm__get16(wire + MCM_OFFSET_FLAGS);
    h.request_id     = mcm__get32(wire + MCM_OFFSET_REQUEST_ID);
    h.payload_length = mcm__get32(wire + MCM_OFFSET_PAYLOAD_LENGTH);
    /* 8..11 全部属于 request_id；12..15 全部属于 payload_length。 */

    *out = h;                 /* 全部解析成功后才提交 */
    return MCM_CODEC_OK;
}

mcm_codec_result mcm_validate_header(const mcm_header *header) {
    if (header == NULL) return MCM_CODEC_INVALID_ARGUMENT;
    if (header->magic != MCM_PROTOCOL_MAGIC) return MCM_CODEC_INVALID_HEADER;
    if (header->version != MCM_PROTOCOL_VERSION) return MCM_CODEC_INVALID_HEADER;
    if (header->request_id == 0u) return MCM_CODEC_INVALID_HEADER;
    if (header->payload_length > MCM_MAX_PAYLOAD_SIZE)
        return MCM_CODEC_INVALID_HEADER;
    /* flags 只允许 {0,1,3}：bit0=RESPONSE，bit1=ERROR，其余位保留必须为 0。
     * 注意 (3) 之外的值一律拒绝；ERROR 不能单独出现（必须有 RESPONSE）。 */
    if ((header->flags & ~(uint16_t)(MCM_FLAG_RESPONSE | MCM_FLAG_ERROR)) != 0u)
        return MCM_CODEC_INVALID_HEADER;
    if ((header->flags & MCM_FLAG_ERROR) != 0u &&
        (header->flags & MCM_FLAG_RESPONSE) == 0u)
        return MCM_CODEC_INVALID_HEADER;
    /* message_type / 方向 属于 dispatcher 的判断，这里不做 */
    return MCM_CODEC_OK;
}

mcm_codec_result mcm_encode_header(const mcm_header *header,
                                   uint8_t *wire, size_t capacity) {
    uint8_t tmp[MCM_HEADER_SIZE];
    mcm_codec_result r;
    if (header == NULL || wire == NULL) return MCM_CODEC_INVALID_ARGUMENT;
    if (capacity < MCM_HEADER_SIZE) return MCM_CODEC_BUFFER_TOO_SMALL;
    if (mcm__overlaps(header, sizeof *header, wire, capacity))
        return MCM_CODEC_INVALID_ARGUMENT;

    r = mcm_validate_header(header);
    if (r != MCM_CODEC_OK) return r;      /* 非法头一个字节都不写 */

    memset(tmp, 0, sizeof tmp);
    mcm__put32(tmp + MCM_OFFSET_MAGIC, header->magic);
    tmp[MCM_OFFSET_VERSION] = header->version;
    tmp[MCM_OFFSET_MESSAGE_TYPE] = header->message_type;
    mcm__put16(tmp + MCM_OFFSET_FLAGS, header->flags);
    mcm__put32(tmp + MCM_OFFSET_REQUEST_ID, header->request_id);
    mcm__put32(tmp + MCM_OFFSET_PAYLOAD_LENGTH, header->payload_length);

    memcpy(wire, tmp, sizeof tmp);
    return MCM_CODEC_OK;
}

/* ------------------------------------------------------------------ */
/* LOGIN_REQUEST：48 字节 payload                                      */
/* ------------------------------------------------------------------ */

mcm_codec_result mcm_encode_login_request(const mcm_login_request *value,
                                         uint8_t *wire, size_t capacity) {
    uint8_t tmp[MCM_LOGIN_REQUEST_SIZE];
    mcm_codec_result r;
    if (value == NULL || wire == NULL) return MCM_CODEC_INVALID_ARGUMENT;
    if (capacity < MCM_LOGIN_REQUEST_SIZE) return MCM_CODEC_BUFFER_TOO_SMALL;
    if (mcm__overlaps(value, sizeof *value, wire, capacity))
        return MCM_CODEC_INVALID_ARGUMENT;

    /* student_id: [A-Za-z0-9_-]；password: 可见 ASCII 0x21..0x7E（不含空格） */
    r = mcm__check_field(value->student_id, MCM_STUDENT_ID_SIZE,
                         0x21u, 0x7Eu);
    if (r != MCM_CODEC_OK) return r;
    for (size_t i = 0u; i < MCM_STUDENT_ID_SIZE &&
                        value->student_id[i] != '\0'; i++) {
        char c = value->student_id[i];
        int ok = (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') ||
                 (c >= '0' && c <= '9') || c == '_' || c == '-';
        if (!ok) return MCM_CODEC_INVALID_PAYLOAD;
    }
    r = mcm__check_field(value->password, MCM_PASSWORD_SIZE, 0x21u, 0x7Eu);
    if (r != MCM_CODEC_OK) return r;

    memset(tmp, 0, sizeof tmp);
    memcpy(tmp + MCM_LOGIN_OFFSET_STUDENT_ID, value->student_id,
           MCM_STUDENT_ID_SIZE);
    memcpy(tmp + MCM_LOGIN_OFFSET_PASSWORD, value->password,
           MCM_PASSWORD_SIZE);

    memcpy(wire, tmp, sizeof tmp);
    return MCM_CODEC_OK;
}

mcm_codec_result mcm_decode_login_request(const uint8_t *wire, size_t wire_size,
                                         mcm_login_request *out) {
    mcm_login_request tmp;
    mcm_codec_result r;
    if (wire == NULL || out == NULL) return MCM_CODEC_INVALID_ARGUMENT;
    if (wire_size != MCM_LOGIN_REQUEST_SIZE) return MCM_CODEC_INVALID_PAYLOAD;
    if (mcm__overlaps(wire, wire_size, out, sizeof tmp))
        return MCM_CODEC_INVALID_ARGUMENT;

    memset(&tmp, 0, sizeof tmp);
    memcpy(tmp.student_id, wire + MCM_LOGIN_OFFSET_STUDENT_ID,
           MCM_STUDENT_ID_SIZE);
    memcpy(tmp.password, wire + MCM_LOGIN_OFFSET_PASSWORD,
           MCM_PASSWORD_SIZE);

    /* 解码端同样执行字符集 + 结尾 0 + 零填充校验（服务器不能信客户端） */
    for (size_t i = 0u; i < MCM_STUDENT_ID_SIZE && tmp.student_id[i] != '\0';
         i++) {
        char c = tmp.student_id[i];
        int ok = (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') ||
                 (c >= '0' && c <= '9') || c == '_' || c == '-';
        if (!ok) return MCM_CODEC_INVALID_PAYLOAD;
    }
    r = mcm__check_field(tmp.student_id, MCM_STUDENT_ID_SIZE, 0x21u, 0x7Eu);
    if (r != MCM_CODEC_OK) return r;
    r = mcm__check_field(tmp.password, MCM_PASSWORD_SIZE, 0x21u, 0x7Eu);
    if (r != MCM_CODEC_OK) return r;

    *out = tmp;
    return MCM_CODEC_OK;
}

/* ------------------------------------------------------------------ */
/* LOGIN_SUCCESS：8 字节 payload，session_id / user_id 必须非 0        */
/* ------------------------------------------------------------------ */

mcm_codec_result mcm_encode_login_success(const mcm_login_success *value,
                                         uint8_t *wire, size_t capacity) {
    uint8_t tmp[MCM_LOGIN_SUCCESS_SIZE];
    if (value == NULL || wire == NULL) return MCM_CODEC_INVALID_ARGUMENT;
    if (capacity < MCM_LOGIN_SUCCESS_SIZE) return MCM_CODEC_BUFFER_TOO_SMALL;
    if (mcm__overlaps(value, sizeof *value, wire, capacity))
        return MCM_CODEC_INVALID_ARGUMENT;
    if (value->session_id == 0u || value->user_id == 0u)
        return MCM_CODEC_INVALID_PAYLOAD;

    memset(tmp, 0, sizeof tmp);
    mcm__put32(tmp + MCM_LOGIN_OFFSET_SESSION_ID, value->session_id);
    mcm__put32(tmp + MCM_LOGIN_OFFSET_USER_ID, value->user_id);
    memcpy(wire, tmp, sizeof tmp);
    return MCM_CODEC_OK;
}

mcm_codec_result mcm_decode_login_success(const uint8_t *wire, size_t wire_size,
                                         mcm_login_success *out) {
    mcm_login_success tmp;
    if (wire == NULL || out == NULL) return MCM_CODEC_INVALID_ARGUMENT;
    if (wire_size != MCM_LOGIN_SUCCESS_SIZE) return MCM_CODEC_INVALID_PAYLOAD;
    if (mcm__overlaps(wire, wire_size, out, sizeof tmp))
        return MCM_CODEC_INVALID_ARGUMENT;

    tmp.session_id = mcm__get32(wire + MCM_LOGIN_OFFSET_SESSION_ID);
    tmp.user_id    = mcm__get32(wire + MCM_LOGIN_OFFSET_USER_ID);
    if (tmp.session_id == 0u || tmp.user_id == 0u)
        return MCM_CODEC_INVALID_PAYLOAD;

    *out = tmp;
    return MCM_CODEC_OK;
}

/* ------------------------------------------------------------------ */
/* ERROR_RESPONSE：4 + message_length 字节                             */
/* ------------------------------------------------------------------ */

mcm_codec_result mcm_encode_error_response(const mcm_error_response *value,
                                          uint8_t *wire, size_t capacity,
                                          size_t *out_size) {
    uint8_t tmp[MCM_ERROR_MAX_PAYLOAD_SIZE];
    size_t need;
    if (value == NULL || wire == NULL || out_size == NULL)
        return MCM_CODEC_INVALID_ARGUMENT;
    /* out_size 也不能与输入或线上输出缓冲区重叠。 */
    if (mcm__overlaps(value, sizeof *value, wire, capacity) ||
        mcm__overlaps(value, sizeof *value, out_size, sizeof *out_size) ||
        mcm__overlaps(wire, capacity, out_size, sizeof *out_size))
        return MCM_CODEC_INVALID_ARGUMENT;
    if (!mcm__status_is_known(value->status_code))
        return MCM_CODEC_INVALID_PAYLOAD;
    /* message_length 是 uint8_t，上限 255 == MCM_ERROR_TEXT_MAX_LENGTH，
     * 类型上不可能越界；这里保留显式注释而非不可达比较，避免
     * -Wtype-limits 告警（该告警在 -Wextra 下会变成 -Werror）。 */
    /* 主机侧终止符必须存在：message[message_length] == '\0' */
    if (value->message[value->message_length] != '\0')
        return MCM_CODEC_INVALID_PAYLOAD;
    /* 长度前缀文本可为空，但每个线上字节必须可打印，不能含 NUL。 */
    for (size_t i = 0u; i < value->message_length; i++) {
        uint8_t c = (uint8_t)value->message[i];
        if (c < 0x20u || c > 0x7Eu) return MCM_CODEC_INVALID_PAYLOAD;
    }

    need = (size_t)MCM_ERROR_PREFIX_SIZE + (size_t)value->message_length;
    if (capacity < need) return MCM_CODEC_BUFFER_TOO_SMALL;

    memset(tmp, 0, need);
    mcm__put16(tmp + MCM_ERROR_OFFSET_STATUS, value->status_code);
    tmp[MCM_ERROR_OFFSET_ORIGINAL_TYPE] = value->original_type;
    tmp[MCM_ERROR_OFFSET_MESSAGE_LENGTH] = value->message_length;
    if (value->message_length > 0u) {
        memcpy(tmp + MCM_ERROR_OFFSET_MESSAGE, value->message,
               (size_t)value->message_length);
    }
    /* 线上不发终止符 */

    memcpy(wire, tmp, need);
    *out_size = need;   /* 仅成功时写 */
    return MCM_CODEC_OK;
}

mcm_codec_result mcm_decode_error_response(const uint8_t *wire,
                                          size_t wire_size,
                                          mcm_error_response *out) {
    mcm_error_response tmp;
    uint8_t ml;
    if (wire == NULL || out == NULL) return MCM_CODEC_INVALID_ARGUMENT;
    if (wire_size < MCM_ERROR_PREFIX_SIZE) return MCM_CODEC_INVALID_PAYLOAD;
    if (mcm__overlaps(wire, wire_size, out, sizeof tmp))
        return MCM_CODEC_INVALID_ARGUMENT;

    ml = wire[MCM_ERROR_OFFSET_MESSAGE_LENGTH];
    /* ml 为 uint8_t，天然 <= 255 == MCM_ERROR_TEXT_MAX_LENGTH，无需再比。
     * 真正的长度一致性由下面这条 wire_size 精确匹配来保证。 */
    if (wire_size != (size_t)MCM_ERROR_PREFIX_SIZE + (size_t)ml)
        return MCM_CODEC_INVALID_PAYLOAD;

    memset(&tmp, 0, sizeof tmp);
    tmp.status_code   = mcm__get16(wire + MCM_ERROR_OFFSET_STATUS);
    tmp.original_type = wire[MCM_ERROR_OFFSET_ORIGINAL_TYPE];
    tmp.message_length = ml;
    if (ml > 0u) {
        memcpy(tmp.message, wire + MCM_ERROR_OFFSET_MESSAGE, (size_t)ml);
        /* 校验文本字符范围 */
        for (uint8_t i = 0u; i < ml; i++) {
            uint8_t c = (uint8_t)tmp.message[i];
            if (c < 0x20u || c > 0x7Eu) return MCM_CODEC_INVALID_PAYLOAD;
        }
    }
    tmp.message[ml] = '\0';    /* 主机侧终止符由 decode 提供 */

    if (!mcm__status_is_known(tmp.status_code))
        return MCM_CODEC_INVALID_PAYLOAD;   /* 未知码不能当合法错误返回 */

    *out = tmp;
    return MCM_CODEC_OK;
}
