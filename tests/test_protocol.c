/* tests/test_protocol.c — MUST Campus Market 公共编解码测试（第一批 / A）
 *
 * 只调用 include/protocol.h 声明的真实函数，不引第三方框架。
 * 覆盖 8 类：黄金字节 / 往返 / 非法零填充 / 长度边界 / 空指针 /
 *          容量不足且输出不变 / 非法字符 / 头部校验矩阵。
 *
 * 编译：
 *   cc -std=c11 -Wall -Wextra -Werror -pedantic -Iinclude \
 *      src/common/protocol.c tests/test_protocol.c -o build/test_protocol
 */

#include "protocol.h"

#include <stdio.h>
#include <string.h>

#include <stdint.h>

static int g_fail = 0, g_total = 0;
static mcm_codec_result g_last_r = MCM_CODEC_OK;
static size_t g_last_n = 0;
static uint8_t g_last_wire[MCM_MAX_FRAME_SIZE];

#define CHECK(cond, msg) do { g_total++; if (!(cond)) { \
    fprintf(stderr, "FAIL %s:%d  %s\n       got r=%d n=%u wire[0..23]=%02x %02x %02x %02x|%02x %02x %02x %02x|%02x %02x %02x %02x|%02x %02x %02x %02x|%02x %02x %02x %02x|%02x %02x %02x %02x\n", \
      __FILE__, __LINE__, (msg), (int)g_last_r, (unsigned)g_last_n, \
      g_last_wire[0],g_last_wire[1],g_last_wire[2],g_last_wire[3],g_last_wire[4],g_last_wire[5],g_last_wire[6],g_last_wire[7], \
      g_last_wire[8],g_last_wire[9],g_last_wire[10],g_last_wire[11],g_last_wire[12],g_last_wire[13],g_last_wire[14],g_last_wire[15], \
      g_last_wire[16],g_last_wire[17],g_last_wire[18],g_last_wire[19],g_last_wire[20],g_last_wire[21],g_last_wire[22],g_last_wire[23]); \
    g_fail++; } } while (0)

/* 记录返回值/长度/缓冲区快照，供 CHECK 失败时打印现场 */
#define PROBE(call, nval, buf, cap) do { \
    size_t _cap = (cap); \
    g_last_r = (call); g_last_n = (nval); \
    memset(g_last_wire, 0, sizeof g_last_wire); \
    memcpy(g_last_wire, (buf), _cap < sizeof g_last_wire ? _cap : sizeof g_last_wire); } while (0)

#define CHECK_UNTOUCHED(call, buf, cap, msg) do { \
    uint8_t _snap[MCM_MAX_FRAME_SIZE]; size_t _cap = (cap); \
    if (_cap > sizeof _snap) _cap = sizeof _snap; \
    memcpy(_snap, (buf), _cap); \
    g_last_r = (call); g_last_n = 0; memcpy(g_last_wire, (buf), _cap < sizeof g_last_wire ? _cap : sizeof g_last_wire); \
    g_total++; \
    if (g_last_r == MCM_CODEC_OK || memcmp(_snap, (buf), _cap) != 0) { \
      fprintf(stderr, "FAIL %s:%d  %s (r=%d)\n", __FILE__, __LINE__, (msg), (int)g_last_r); g_fail++; } } while (0)

#define FILL_POISON(buf, n) memset((buf), 0xAA, (n))


#include "fixtures/login/vectors.h"

static mcm_login_request make_req(const char *id, const char *pw) {
    mcm_login_request r; memset(&r, 0, sizeof r);
    size_t id_len = strlen(id), pw_len = strlen(pw);
    memcpy(r.student_id, id, id_len < sizeof r.student_id ? id_len : sizeof r.student_id);
    memcpy(r.password, pw, pw_len < sizeof r.password ? pw_len : sizeof r.password);
    return r;
}

/* 把 header + payload 拼成一整帧后编码，再与黄金帧逐字节比对 */
static mcm_codec_result encode_full_login(const mcm_login_request *in, uint32_t rid,
                                          uint8_t *frame) {
    mcm_header h = {MCM_PROTOCOL_MAGIC, MCM_PROTOCOL_VERSION, MCM_MSG_LOGIN,
                    MCM_FLAGS_REQUEST, rid, MCM_LOGIN_REQUEST_SIZE};
    mcm_codec_result r = mcm_encode_header(&h, frame, MCM_HEADER_SIZE);
    if (r != MCM_CODEC_OK) return r;
    return mcm_encode_login_request(in, frame + MCM_HEADER_SIZE,
                                    MCM_LOGIN_REQUEST_SIZE);
}

static mcm_codec_result encode_full_error(const mcm_error_response *e, uint32_t rid,
                                          uint8_t *frame, size_t *out_size) {
    mcm_header h = {MCM_PROTOCOL_MAGIC, MCM_PROTOCOL_VERSION, MCM_MSG_ERROR_RESPONSE,
                    MCM_FLAGS_FAILURE, rid,
                    (uint32_t)(MCM_ERROR_PREFIX_SIZE + e->message_length)};
    size_t n = 0;
    mcm_codec_result r = mcm_encode_error_response(e, frame + MCM_HEADER_SIZE,
                                                   MCM_MAX_FRAME_SIZE - MCM_HEADER_SIZE, &n);
    if (r != MCM_CODEC_OK) return r;
    r = mcm_encode_header(&h, frame, MCM_HEADER_SIZE);
    if (r != MCM_CODEC_OK) return r;
    *out_size = MCM_HEADER_SIZE + n;
    return MCM_CODEC_OK;
}

static mcm_error_response make_err(uint16_t code, const char *text) {
    mcm_error_response e; memset(&e, 0, sizeof e);
    e.status_code = code;
    e.original_type = MCM_MSG_LOGIN;
    e.message_length = (uint8_t)strlen(text);
    memcpy(e.message, text, e.message_length);
    e.message[e.message_length] = '\0';   /* 主机侧终止符，编码时不上线 */
    return e;
}

/* ---------------- 1) 黄金样例逐字节 ---------------- */
static void t_golden(void) {
    uint8_t wire[MCM_MAX_FRAME_SIZE];
    size_t n = 0;
    mcm_header h; mcm_login_request req, back; mcm_login_success s, sb; mcm_error_response e;

    /* 1a 正确登录请求 == 64 字节黄金帧 */
    req = make_req("demo_seller", "demo123");
    FILL_POISON(wire, sizeof wire);
    PROBE(encode_full_login(&req, 42u, wire), 0, wire, sizeof wire);
    CHECK(g_last_r == MCM_CODEC_OK, "encode golden request");
    CHECK(memcmp(wire, GOLDEN_REQ_OK, sizeof GOLDEN_REQ_OK) == 0,
          "golden login_request bytes identical");

    /* 1b 成功响应 == 24 字节黄金帧 */
    s.session_id = 1001u; s.user_id = 1u;
    FILL_POISON(wire, sizeof wire);
    {
        mcm_header hh = {MCM_PROTOCOL_MAGIC, MCM_PROTOCOL_VERSION, MCM_MSG_LOGIN,
                         MCM_FLAGS_SUCCESS, 42u, MCM_LOGIN_SUCCESS_SIZE};
        mcm_codec_result r = mcm_encode_header(&hh, wire, MCM_HEADER_SIZE);
        if (r == MCM_CODEC_OK)
            r = mcm_encode_login_success(&s, wire + MCM_HEADER_SIZE, MCM_LOGIN_SUCCESS_SIZE);
        PROBE(r, 0, wire, sizeof wire);
        CHECK(g_last_r == MCM_CODEC_OK, "encode golden success");
    }
    CHECK(memcmp(wire, GOLDEN_RESP_OK, sizeof GOLDEN_RESP_OK) == 0,
          "golden login_success bytes identical");

    /* 1c 解码黄金请求：头 + payload 字段回读 */
    CHECK(mcm_decode_header(GOLDEN_REQ_OK, sizeof GOLDEN_REQ_OK, &h) == MCM_CODEC_OK, "decode req hdr");
    CHECK(mcm_validate_header(&h) == MCM_CODEC_OK, "validate req hdr");
    CHECK(h.magic == MCM_PROTOCOL_MAGIC, "hdr magic 4D434D31");
    CHECK(h.version == MCM_PROTOCOL_VERSION, "hdr version 1");
    CHECK(h.message_type == MCM_MSG_LOGIN, "hdr type LOGIN");
    CHECK(h.flags == MCM_FLAGS_REQUEST, "hdr flags 0000");
    CHECK(h.request_id == 42u, "hdr request_id 42");
    CHECK(h.payload_length == 48u, "hdr payload 48");
    CHECK(GOLDEN_REQ_OK[8] == 0 && GOLDEN_REQ_OK[9] == 0 &&
          GOLDEN_REQ_OK[10] == 0 && GOLDEN_REQ_OK[11] == 42,
          "golden request_id occupies all four bytes 8..11");
    memset(&back, 0xAA, sizeof back);
    CHECK(mcm_decode_login_request(GOLDEN_REQ_OK + MCM_HEADER_SIZE, h.payload_length, &back) == MCM_CODEC_OK,
          "decode golden req payload");
    CHECK(strcmp(back.student_id, "demo_seller") == 0, "student_id roundtrip");
    CHECK(strcmp(back.password, "demo123") == 0, "password roundtrip");

    /* 1d 解码黄金成功响应 */
    CHECK(mcm_decode_header(GOLDEN_RESP_OK, sizeof GOLDEN_RESP_OK, &h) == MCM_CODEC_OK, "decode resp hdr");
    CHECK(mcm_validate_header(&h) == MCM_CODEC_OK, "validate resp hdr");
    CHECK(h.flags == MCM_FLAGS_SUCCESS, "resp flags 0001");
    CHECK(h.payload_length == 8u, "resp payload 8");
    memset(&sb, 0, sizeof sb);
    CHECK(mcm_decode_login_success(GOLDEN_RESP_OK + MCM_HEADER_SIZE, 8u, &sb) == MCM_CODEC_OK,
          "decode golden success");
    CHECK(sb.session_id == 1001u && sb.user_id == 1u, "session_id=1001 user_id=1");

    /* 1e 三条黄金错误响应的头部与负载 */
    e = make_err(MCM_STATUS_DUPLICATE_LOGIN, "duplicate login");   /* 1003, 15 字节 */
    FILL_POISON(wire, sizeof wire); n = 0;
    PROBE(encode_full_error(&e, 42u, wire, &n), n, wire, sizeof wire);
    CHECK(g_last_r == MCM_CODEC_OK, "encode dup err");
    CHECK(n == sizeof GOLDEN_ERR_DUP, "dup err frame 35 bytes");
    CHECK(memcmp(wire, GOLDEN_ERR_DUP, n) == 0, "golden login_duplicate bytes identical");
    CHECK(mcm_decode_header(GOLDEN_ERR_DUP, sizeof GOLDEN_ERR_DUP, &h) == MCM_CODEC_OK, "dup hdr");
    CHECK(mcm_validate_header(&h) == MCM_CODEC_OK, "dup hdr validate");
    CHECK(h.message_type == MCM_MSG_ERROR_RESPONSE && h.flags == MCM_FLAGS_FAILURE, "dup err type/flags");
    CHECK(h.payload_length == 4u + 15u, "dup err payload 19");
    memset(&e, 0xAA, sizeof e);
    CHECK(mcm_decode_error_response(GOLDEN_ERR_DUP + MCM_HEADER_SIZE, h.payload_length, &e) == MCM_CODEC_OK,
          "decode dup err payload");
    CHECK(e.status_code == MCM_STATUS_DUPLICATE_LOGIN && e.original_type == MCM_MSG_LOGIN, "1003 / orig LOGIN");
    CHECK(e.message_length == 15u, "duplicate login length 15");
    CHECK(strcmp(e.message, "duplicate login") == 0, "dup err text + terminator");

    e = make_err(MCM_STATUS_INVALID_CREDENTIALS, "invalid credentials");  /* 1004, 19 字节 */
    FILL_POISON(wire, sizeof wire); n = 0;
    PROBE(encode_full_error(&e, 42u, wire, &n), n, wire, sizeof wire);
    CHECK(g_last_r == MCM_CODEC_OK, "encode badpw err");
    CHECK(n == sizeof GOLDEN_ERR_BADPW, "badpw err frame 39 bytes");
    CHECK(memcmp(wire, GOLDEN_ERR_BADPW, n) == 0, "golden login_invalid_credentials bytes identical");

    e = make_err(MCM_STATUS_INVALID_MESSAGE, "invalid login payload");    /* 1001, 21 字节 */
    FILL_POISON(wire, sizeof wire); n = 0;
    PROBE(encode_full_error(&e, 42u, wire, &n), n, wire, sizeof wire);
    CHECK(g_last_r == MCM_CODEC_OK, "encode pad err");
    CHECK(n == sizeof GOLDEN_ERR_BAD_PADDING, "pad err frame 41 bytes");
    CHECK(memcmp(wire, GOLDEN_ERR_BAD_PADDING, n) == 0, "golden login_invalid_message bytes identical");

    /* 1f wrongpw 请求黄金帧 */
    req = make_req("demo_seller", "wrongpw");
    FILL_POISON(wire, sizeof wire);
    PROBE(encode_full_login(&req, 42u, wire), 0, wire, sizeof wire);
    CHECK(g_last_r == MCM_CODEC_OK, "encode badpw req");
    CHECK(memcmp(wire, GOLDEN_REQ_BADPW, sizeof GOLDEN_REQ_BADPW) == 0,
          "golden login_wrong_password bytes identical");

    /* 1g 非法零填充请求：整帧偏移 31 = student_id[15] = 0x58，解码必须拒 */
    CHECK(GOLDEN_REQ_BAD_PADDING[31] == 0x58, "bad padding byte at frame offset 31");
    PROBE(mcm_decode_login_request(GOLDEN_REQ_BAD_PADDING + MCM_HEADER_SIZE,
                                   MCM_LOGIN_REQUEST_SIZE, &back), 0, wire, sizeof wire);
    CHECK(g_last_r == MCM_CODEC_INVALID_PAYLOAD, "bad zero padding -> INVALID_PAYLOAD");
    /* 编码端同样要拒 */
    req = make_req("demo_seller", "demo123");
    req.student_id[15] = 'X';
    CHECK_UNTOUCHED(mcm_encode_login_request(&req, wire, MCM_LOGIN_REQUEST_SIZE),
                    wire, MCM_LOGIN_REQUEST_SIZE, "encode rejects sid padding");

    /* 1h 同连接重放同一 request_id 得到同一响应字节（会话层去重是 B 的活，编解码必须幂等） */
    {
        uint8_t w1[64], w2[64];
        mcm_login_request r1 = make_req("demo_seller", "demo123");
        CHECK(encode_full_login(&r1, 42u, w1) == MCM_CODEC_OK, "replay enc 1");
        CHECK(encode_full_login(&r1, 42u, w2) == MCM_CODEC_OK, "replay enc 2");
        CHECK(memcmp(w1, w2, sizeof w1) == 0, "same rid -> identical bytes");
    }
}

/* ---------------- 2) encode → decode 往返一致性 ---------------- */
static void t_roundtrip(void) {
    const char *ids[] = {"a", "demo_seller", "AB-09_zz", "8"};
    const char *pws[] = {"x", "demo123", "~!@#$%^&*()_+{}|:<>?/",
                         "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"};
    size_t i;
    for (i = 0; i < 4; i++) {
        mcm_login_request in = make_req(ids[i], pws[i]);
        mcm_login_request out;
        uint8_t wire[MCM_LOGIN_REQUEST_SIZE];
        CHECK(mcm_encode_login_request(&in, wire, sizeof wire) == MCM_CODEC_OK,
              "rt encode");
        memset(&out, 0x5A, sizeof out);
        CHECK(mcm_decode_login_request(wire, sizeof wire, &out) == MCM_CODEC_OK,
              "rt decode");
        CHECK(strcmp(out.student_id, ids[i]) == 0, "rt student_id");
        CHECK(strcmp(out.password, pws[i]) == 0, "rt password");
    }
    /* 头往返 */
    {
        mcm_header h = {MCM_PROTOCOL_MAGIC, MCM_PROTOCOL_VERSION,
                        MCM_MSG_LOGIN, MCM_FLAGS_REQUEST, 42u, 48u};
        uint8_t wire[MCM_HEADER_SIZE];
        mcm_header o;
        FILL_POISON(wire, sizeof wire);
        CHECK(mcm_encode_header(&h, wire, sizeof wire) == MCM_CODEC_OK,
              "hdr rt encode");
        CHECK(mcm_decode_header(wire, sizeof wire, &o) == MCM_CODEC_OK,
              "hdr rt decode");
        CHECK(h.magic == o.magic && h.version == o.version &&
              h.message_type == o.message_type && h.flags == o.flags &&
              h.request_id == o.request_id && h.payload_length == o.payload_length,
              "hdr roundtrip identical");
    }
    /* success 往返 + 最大长度错误消息往返 */
    {
        mcm_login_success s = {0xFFFFFFFFu, 0x00000001u};
        mcm_login_success so;
        uint8_t wire[8];
        mcm_error_response e, eo;
        uint8_t ewire[MCM_ERROR_MAX_PAYLOAD_SIZE];
        size_t n = 0;
        char big[MCM_ERROR_TEXT_MAX_LENGTH + 1u];
        size_t k;

        CHECK(mcm_encode_login_success(&s, wire, sizeof wire) == MCM_CODEC_OK,
              "succ rt encode");
        CHECK(mcm_decode_login_success(wire, sizeof wire, &so) == MCM_CODEC_OK,
              "succ rt decode");
        CHECK(so.session_id == s.session_id && so.user_id == s.user_id,
              "succ roundtrip");

        for (k = 0; k < MCM_ERROR_TEXT_MAX_LENGTH; k++)
            big[k] = (char)(0x20u + (uint8_t)(k % 95u));   /* 0x20..0x7E */
        big[MCM_ERROR_TEXT_MAX_LENGTH] = '\0';
        memset(&e, 0, sizeof e);
        e.status_code = MCM_STATUS_INTERNAL_ERROR;
        e.original_type = 0x42u;      /* 未知/原始类型也要原样回传 */
        e.message_length = MCM_ERROR_TEXT_MAX_LENGTH;
        memcpy(e.message, big, (size_t)e.message_length + 1u);
        FILL_POISON(ewire, sizeof ewire);
        CHECK(mcm_encode_error_response(&e, ewire, sizeof ewire, &n) ==
                  MCM_CODEC_OK, "max err encode");
        CHECK(n == MCM_ERROR_MAX_PAYLOAD_SIZE, "max err size 259");
        memset(&eo, 0x33, sizeof eo);
        CHECK(mcm_decode_error_response(ewire, n, &eo) == MCM_CODEC_OK,
              "max err decode");
        CHECK(eo.status_code == e.status_code, "max err status");
        CHECK(eo.original_type == 0x42u, "original_type preserved");
        CHECK(eo.message_length == MCM_ERROR_TEXT_MAX_LENGTH, "max err len");
        CHECK(strcmp(eo.message, big) == 0, "max err text roundtrip");
    }
}

/* ---------------- 3) 非法零填充 ---------------- */
static void t_bad_padding(void) {
    mcm_login_request back;
    uint8_t wire[MCM_LOGIN_REQUEST_SIZE];
    size_t i;

    /* student_id 的 padding 区任一字节非 0 */
    for (i = 12; /* 保留 student_id[11] 的第一个终止符 */ i < MCM_STUDENT_ID_SIZE; i++) {
        mcm_login_request r = make_req("demo_seller", "demo123");
        r.student_id[i] = 'X';
        uint8_t clean[MCM_LOGIN_REQUEST_SIZE]; memset(clean, 0, sizeof clean);
        CHECK_UNTOUCHED(mcm_encode_login_request(&r, clean, sizeof clean), clean, sizeof clean, "encode rejects sid padding");
        /* 手工构造绕过 encoder，解码端也必须拒 */
        memcpy(wire, GOLDEN_REQ_OK + MCM_HEADER_SIZE, sizeof wire);
        wire[i] = (uint8_t)'X';
        PROBE(mcm_decode_login_request(wire, sizeof wire, &back), 0, wire, sizeof wire); CHECK(g_last_r == MCM_CODEC_INVALID_PAYLOAD, "decode rejects sid padding");
    }
    /* password 的 padding 区 */
    for (i = 8; /* 保留 password[7] 的第一个终止符 */ i < MCM_PASSWORD_SIZE; i++) {
        mcm_login_request r = make_req("demo_seller", "demo123");
        uint8_t w2[MCM_LOGIN_REQUEST_SIZE];
        r.password[i] = 'Y';
        CHECK(mcm_encode_login_request(&r, w2, sizeof w2) ==
                  MCM_CODEC_INVALID_PAYLOAD, "encode rejects pw padding");
        memcpy(w2, GOLDEN_REQ_OK + MCM_HEADER_SIZE, sizeof w2);
        w2[MCM_LOGIN_OFFSET_PASSWORD + i] = (uint8_t)'Y';
        CHECK(mcm_decode_login_request(w2, sizeof w2, &back) ==
                  MCM_CODEC_INVALID_PAYLOAD, "decode rejects pw padding");
    }
    /* 完全没有结尾 0（16 字节塞满） */
    {
        mcm_login_request r;
        memset(&r, 0, sizeof r);
        memset(r.student_id, 'a', MCM_STUDENT_ID_SIZE);
        memcpy(r.password, "demo123", sizeof "demo123");
        CHECK(mcm_encode_login_request(&r, wire, sizeof wire) ==
                  MCM_CODEC_INVALID_PAYLOAD, "no sid terminator -> reject");
        memset(&r, 0, sizeof r);
        memcpy(r.student_id, "demo_seller", sizeof "demo_seller");
        memset(r.password, 'b', MCM_PASSWORD_SIZE);
        CHECK(mcm_encode_login_request(&r, wire, sizeof wire) ==
                  MCM_CODEC_INVALID_PAYLOAD, "no pw terminator -> reject");
    }
}

/* ---------------- 4) 长度边界 ---------------- */
static void t_length_edges(void) {
    mcm_login_request back;
    mcm_login_success so;
    mcm_error_response eo;
    uint8_t buf[64];
    mcm_header h;

    /* payload 长度必须精确等于 48 / 8 */
    CHECK(mcm_decode_login_request(GOLDEN_REQ_OK + MCM_HEADER_SIZE, 47u,
                                   &back) == MCM_CODEC_INVALID_PAYLOAD,
          "login req 47 -> INVALID_PAYLOAD");
    CHECK(mcm_decode_login_request(GOLDEN_REQ_OK + MCM_HEADER_SIZE, 49u,
                                   &back) == MCM_CODEC_INVALID_PAYLOAD,
          "login req 49 -> INVALID_PAYLOAD");
    CHECK(mcm_decode_login_request(GOLDEN_REQ_OK + MCM_HEADER_SIZE, 0u,
                                   &back) == MCM_CODEC_INVALID_PAYLOAD,
          "login req 0 -> INVALID_PAYLOAD");
    CHECK(mcm_decode_login_success(GOLDEN_RESP_OK + MCM_HEADER_SIZE, 7u,
                                   &so) == MCM_CODEC_INVALID_PAYLOAD,
          "login success 7 -> INVALID_PAYLOAD");
    CHECK(mcm_decode_login_success(GOLDEN_RESP_OK + MCM_HEADER_SIZE, 9u,
                                   &so) == MCM_CODEC_INVALID_PAYLOAD,
          "login success 9 -> INVALID_PAYLOAD");

    /* 头：15 字节 = 半包（BUFFER_TOO_SMALL，不是错误）；16 字节刚好 */
    CHECK(mcm_decode_header(GOLDEN_REQ_OK, 15u, &h) ==
              MCM_CODEC_BUFFER_TOO_SMALL, "header 15 -> TOO_SMALL");
    CHECK(mcm_decode_header(GOLDEN_REQ_OK, 0u, &h) ==
              MCM_CODEC_BUFFER_TOO_SMALL, "header 0 -> TOO_SMALL");
    CHECK(mcm_decode_header(GOLDEN_REQ_OK, 16u, &h) == MCM_CODEC_OK,
          "header exactly 16 -> OK");

    /* payload_length 上限：4096 合法，4097 必须拒（在 validate 层） */
    {
        mcm_header ok_max = {MCM_PROTOCOL_MAGIC, MCM_PROTOCOL_VERSION,
                             MCM_MSG_LOGIN, MCM_FLAGS_REQUEST, 9u, 4096u};
        mcm_header too_big = ok_max;
        too_big.payload_length = MCM_MAX_PAYLOAD_SIZE + 1u;
        CHECK(mcm_validate_header(&ok_max) == MCM_CODEC_OK,
              "payload 4096 accepted");
        CHECK(mcm_validate_header(&too_big) == MCM_CODEC_INVALID_HEADER,
              "payload 4097 -> INVALID_HEADER");
    }

    /* error：message_length 与 wire_size 差 1 必须拒；空消息（4 字节）合法 */
    {
        const uint8_t *e = GOLDEN_ERR_BADPW + MCM_HEADER_SIZE;
        CHECK(mcm_decode_error_response(e, 4u + 19u - 1u, &eo) ==
                  MCM_CODEC_INVALID_PAYLOAD, "err len-1 -> INVALID_PAYLOAD");
        CHECK(mcm_decode_error_response(e, 4u + 19u + 1u, &eo) ==
                  MCM_CODEC_INVALID_PAYLOAD, "err len+1 -> INVALID_PAYLOAD");
        CHECK(mcm_decode_error_response(e, 3u, &eo) ==
                  MCM_CODEC_INVALID_PAYLOAD, "err 3 bytes -> INVALID_PAYLOAD");
        CHECK(mcm_decode_error_response(e, 4u, &eo) ==
                  MCM_CODEC_INVALID_PAYLOAD,
              "err: wire 4 bytes but len field says 19 -> reject");
    }
    {
        /* 真正的空消息：len=0，线上只有 4 字节 */
        static const uint8_t empty_err[4] = {0x03, 0xEC, 0x01, 0x00};
        memset(&eo, 0x5C, sizeof eo);
        CHECK(mcm_decode_error_response(empty_err, 4u, &eo) == MCM_CODEC_OK,
              "err empty text decode OK");
        CHECK(eo.message_length == 0u && eo.message[0] == '\0',
              "err empty text terminator");
        FILL_POISON(buf, sizeof buf);
        {
            size_t n = 0xBAD;
            CHECK(mcm_encode_error_response(&eo, buf, 3u, &n) ==
                      MCM_CODEC_BUFFER_TOO_SMALL, "err cap 3 -> TOO_SMALL");
            CHECK(n == 0xBADu, "out_size untouched on TOO_SMALL");
            CHECK(mcm_encode_error_response(&eo, buf, 4u, &n) == MCM_CODEC_OK,
                  "err cap 4 -> OK");
            CHECK(n == 4u, "err empty wire size 4");
        }
    }
    /* success 容量边界 */
    {
        mcm_login_success s = {1u, 2u};
        size_t n = 0xBAD;
        FILL_POISON(buf, sizeof buf);
        CHECK(mcm_encode_login_success(&s, buf, 7u) ==
                  MCM_CODEC_BUFFER_TOO_SMALL, "succ cap 7 -> TOO_SMALL");
        {
            mcm_login_request rr = make_req("a", "b");
            CHECK(mcm_encode_login_request(&rr, buf, 47u) ==
                      MCM_CODEC_BUFFER_TOO_SMALL, "req cap 47 -> TOO_SMALL");
        }
        CHECK(mcm_encode_header(&(mcm_header){MCM_PROTOCOL_MAGIC,
                                             MCM_PROTOCOL_VERSION,
                                             MCM_MSG_LOGIN, 0u, 1u, 0u},
                                buf, 15u) == MCM_CODEC_BUFFER_TOO_SMALL,
              "hdr cap 15 -> TOO_SMALL");
        (void)n;
    }
}

/* ---------------- 5) 空指针 ---------------- */
static void t_null_args(void) {
    mcm_header h;
    mcm_login_request r;
    mcm_login_success s;
    mcm_error_response e;
    uint8_t buf[64];
    size_t n = 0;

    CHECK(mcm_decode_header(NULL, 64u, &h) == MCM_CODEC_INVALID_ARGUMENT,
          "decode_header NULL wire");
    CHECK(mcm_decode_header(GOLDEN_REQ_OK, sizeof GOLDEN_REQ_OK, NULL) ==
              MCM_CODEC_INVALID_ARGUMENT, "decode_header NULL out");
    CHECK(mcm_validate_header(NULL) == MCM_CODEC_INVALID_ARGUMENT,
          "validate_header NULL");
    CHECK(mcm_encode_header(NULL, buf, sizeof buf) == MCM_CODEC_INVALID_ARGUMENT,
          "encode_header NULL header");
    CHECK(mcm_encode_header(&h, NULL, sizeof buf) == MCM_CODEC_INVALID_ARGUMENT,
          "encode_header NULL wire");

    r = make_req("demo_seller", "demo123");
    CHECK(mcm_encode_login_request(NULL, buf, sizeof buf) ==
              MCM_CODEC_INVALID_ARGUMENT, "enc req NULL in");
    CHECK(mcm_encode_login_request(&r, NULL, sizeof buf) ==
              MCM_CODEC_INVALID_ARGUMENT, "enc req NULL out");
    CHECK(mcm_decode_login_request(NULL, 48u, &r) ==
              MCM_CODEC_INVALID_ARGUMENT, "dec req NULL wire");
    CHECK(mcm_decode_login_request(buf, 48u, NULL) ==
              MCM_CODEC_INVALID_ARGUMENT, "dec req NULL out");

    s.session_id = 1u; s.user_id = 1u;
    CHECK(mcm_encode_login_success(NULL, buf, 8u) ==
              MCM_CODEC_INVALID_ARGUMENT, "enc succ NULL in");
    CHECK(mcm_encode_login_success(&s, NULL, 8u) ==
              MCM_CODEC_INVALID_ARGUMENT, "enc succ NULL out");
    CHECK(mcm_decode_login_success(NULL, 8u, &s) ==
              MCM_CODEC_INVALID_ARGUMENT, "dec succ NULL wire");
    CHECK(mcm_decode_login_success(buf, 8u, NULL) ==
              MCM_CODEC_INVALID_ARGUMENT, "dec succ NULL out");

    memset(&e, 0, sizeof e);
    e.status_code = MCM_STATUS_INVALID_MESSAGE;
    e.original_type = MCM_MSG_LOGIN;
    e.message_length = 3u;
    memcpy(e.message, "bad", 3);
    e.message[3] = '\0';
    CHECK(mcm_encode_error_response(NULL, buf, sizeof buf, &n) ==
              MCM_CODEC_INVALID_ARGUMENT, "enc err NULL in");
    CHECK(mcm_encode_error_response(&e, NULL, sizeof buf, &n) ==
              MCM_CODEC_INVALID_ARGUMENT, "enc err NULL out");
    CHECK(mcm_encode_error_response(&e, buf, sizeof buf, NULL) ==
              MCM_CODEC_INVALID_ARGUMENT, "enc err NULL out_size rejected");
    CHECK(mcm_decode_error_response(NULL, 4u, &e) ==
              MCM_CODEC_INVALID_ARGUMENT, "dec err NULL wire");
    CHECK(mcm_decode_error_response(buf, 4u, NULL) ==
              MCM_CODEC_INVALID_ARGUMENT, "dec err NULL out");
}

/* ---------------- 6) 容量不足 + 失败后输出不变 ---------------- */
static void t_capacity_and_no_side_effects(void) {
    mcm_login_request r = make_req("demo_seller", "demo123");
    mcm_login_success s = {1001u, 1u};
    mcm_error_response e;
    mcm_header h = {MCM_PROTOCOL_MAGIC, MCM_PROTOCOL_VERSION,
                    MCM_MSG_LOGIN, MCM_FLAGS_REQUEST, 1u, 48u};
    uint8_t buf[64];
    size_t n;

    memset(&e, 0, sizeof e);
    e.status_code = MCM_STATUS_INVALID_CREDENTIALS;
    e.original_type = MCM_MSG_LOGIN;
    e.message_length = (uint8_t)strlen("invalid credentials");
    memcpy(e.message, "invalid credentials", e.message_length);
    e.message[e.message_length] = '\0';

    FILL_POISON(buf, sizeof buf); n = 0xBADu;
    CHECK_UNTOUCHED(mcm_encode_login_request(&r, buf, 47u), buf, sizeof buf,
                    "enc req cap47");
    CHECK_UNTOUCHED(mcm_encode_login_success(&s, buf, 7u), buf, sizeof buf,
                    "enc succ cap7");
    CHECK_UNTOUCHED(mcm_encode_header(&h, buf, 15u), buf, sizeof buf,
                    "enc hdr cap15");
    CHECK_UNTOUCHED(mcm_encode_error_response(&e, buf, 4u + 19u - 1u, &n),
                    buf, sizeof buf, "enc err cap-1");
    CHECK(n == 0xBADu, "out_size unchanged after TOO_SMALL");

    /* 语义非法也必须零副作用 */
    FILL_POISON(buf, sizeof buf);
    {
        mcm_login_request bad = make_req("bad id!", "demo123");
        CHECK_UNTOUCHED(mcm_encode_login_request(&bad, buf, sizeof buf), buf,
                        sizeof buf, "enc req bad charset");
    }
    {
        mcm_login_success z = {0u, 1u};
        CHECK_UNTOUCHED(mcm_encode_login_success(&z, buf, sizeof buf), buf,
                        sizeof buf, "enc succ session_id=0");
        z.session_id = 1u; z.user_id = 0u;
        CHECK_UNTOUCHED(mcm_encode_login_success(&z, buf, sizeof buf), buf,
                        sizeof buf, "enc succ user_id=0");
    }
    {
        mcm_error_response be = e;
        be.status_code = 4242u;                 /* 未知码 */
        CHECK_UNTOUCHED(mcm_encode_error_response(&be, buf, sizeof buf, &n),
                        buf, sizeof buf, "enc err unknown status");
        be = e;
        be.message[be.message_length] = 'x';    /* 缺主机侧终止符 */
        CHECK_UNTOUCHED(mcm_encode_error_response(&be, buf, sizeof buf, &n),
                        buf, sizeof buf, "enc err missing terminator");
        be = e;
        be.message[0] = (char)0x1F;             /* 控制字符 */
        CHECK_UNTOUCHED(mcm_encode_error_response(&be, buf, sizeof buf, &n),
                        buf, sizeof buf, "enc err CTL in text");
        be = e;
        be.message_length = 200u;  /* 声称的文本长度包含了 NUL 字节 */
        CHECK_UNTOUCHED(mcm_encode_error_response(&be, buf, sizeof buf, &n),
                        buf, sizeof buf, "enc err text length includes NUL");
    }
    /* 解码失败同样不写输出 */
    {
        mcm_login_request out;
        mcm_login_success so = {0};
        mcm_error_response eo = {0};
        mcm_header ho;
        memset(&out, 0x5A, sizeof out);
        memcpy(&ho, &h, sizeof ho);
        CHECK_UNTOUCHED(mcm_decode_header(GOLDEN_REQ_OK, 15u, &ho), &ho,
                        sizeof ho, "dec hdr short");
        CHECK_UNTOUCHED(mcm_decode_login_request(
                            GOLDEN_REQ_BAD_PADDING + MCM_HEADER_SIZE, 48u, &out),
                        &out, sizeof out, "dec req bad padding");
        CHECK_UNTOUCHED(mcm_decode_login_success(
                            GOLDEN_RESP_OK + MCM_HEADER_SIZE, 7u, &so),
                        &so, sizeof so, "dec succ short");
        CHECK_UNTOUCHED(mcm_decode_error_response(
                            GOLDEN_ERR_BADPW + MCM_HEADER_SIZE,
                            4u + 19u - 1u, &eo),
                        &eo, sizeof eo, "dec err len mismatch");
    }
    /* 输入输出重叠必须拒绝 */
    {
        uint8_t one[64];
        memcpy(one, GOLDEN_REQ_OK + MCM_HEADER_SIZE, 48u);
        CHECK(mcm_encode_login_request((const mcm_login_request *)(void *)one,
                                       one, sizeof one) ==
                  MCM_CODEC_INVALID_ARGUMENT, "overlap enc req -> reject");
        CHECK(mcm_decode_login_request(one, 48u,
                                       (mcm_login_request *)(void *)one) ==
                  MCM_CODEC_INVALID_ARGUMENT, "overlap dec req -> reject");
    }
}

/* ---------------- 7) 非法字符 / 学号字符集 ---------------- */
static void t_charset(void) {
    mcm_login_request r;
    uint8_t wire[MCM_LOGIN_REQUEST_SIZE];
    const char *bad_ids[] = {"has space", "a b", "a.b", "a@b", "a/", ":",
                             "hello,world", "", "a\x7f" "b", "a\x01" "b", "toolongstudentid"};
    const char *bad_pws[] = {"sp ace", "tab\there", "del\x7f" "", "nl\n",
                             "cr\r", "", "\x01\x02" "", "\xc3\xa9", "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"};
    const char *good_ids[] = {"A", "z", "0", "aB9-_", "demo_seller",
                              "abcdefghijklmno"};   /* colon excluded; 15 字符 = 上限 */
    const char *good_pws[] = {"~!@#$%^&*()_+{}|:<>?/", "0123456789",
                              "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"}; /* 31 = 上限 */
    size_t i;

    for (i = 0; i < sizeof bad_ids / sizeof *bad_ids; i++) {
        r = make_req(bad_ids[i], "demo123");
        CHECK(mcm_encode_login_request(&r, wire, sizeof wire) ==
                  MCM_CODEC_INVALID_PAYLOAD, "bad student_id rejected");
    }
    for (i = 0; i < sizeof bad_pws / sizeof *bad_pws; i++) {
        r = make_req("demo_seller", bad_pws[i]);
        CHECK(mcm_encode_login_request(&r, wire, sizeof wire) ==
                  MCM_CODEC_INVALID_PAYLOAD, "bad password rejected");
    }
    for (i = 0; i < sizeof good_ids / sizeof *good_ids; i++) {
        r = make_req(good_ids[i], "pw-ok");
        CHECK(mcm_encode_login_request(&r, wire, sizeof wire) == MCM_CODEC_OK,
              "good student_id accepted");
    }
    for (i = 0; i < sizeof good_pws / sizeof *good_pws; i++) {
        r = make_req("demo_seller", good_pws[i]);
        CHECK(mcm_encode_login_request(&r, wire, sizeof wire) == MCM_CODEC_OK,
              "good password accepted");
    }
    /* 超长必须拒（16 字符学号 / 32 字符密码） */
    r = make_req("abcdefghijklmnop", "pw-ok");   /* 16 字符，无空间放假 0 */
    CHECK(mcm_encode_login_request(&r, wire, sizeof wire) ==
              MCM_CODEC_INVALID_PAYLOAD, "student_id 16 chars -> reject");
    r = make_req("demo_seller",
                 "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA");  /* 32 字符 */
    CHECK(mcm_encode_login_request(&r, wire, sizeof wire) ==
              MCM_CODEC_INVALID_PAYLOAD, "password 32 chars -> reject");
}

/* ---------------- 8) 头部校验矩阵 ---------------- */
static void t_header_matrix(void) {
    mcm_header h;
    uint8_t wire[MCM_HEADER_SIZE];
    mcm_header o;

#define BASE_HDR \
    (mcm_header){MCM_PROTOCOL_MAGIC, MCM_PROTOCOL_VERSION, MCM_MSG_LOGIN, \
                 MCM_FLAGS_REQUEST, 1u, 48u}

    h = BASE_HDR;
    CHECK(mcm_validate_header(&h) == MCM_CODEC_OK, "baseline header OK");

    h = BASE_HDR; h.magic = 0x4D434D32u;      /* "MCM2" */
    CHECK(mcm_validate_header(&h) == MCM_CODEC_INVALID_HEADER, "bad magic");
    h = BASE_HDR; h.magic = 0x314D434Du;      /* 字节序写反 */
    {
        uint8_t clean[MCM_HEADER_SIZE];
        FILL_POISON(clean, sizeof clean);
        CHECK(mcm_encode_header(&h, clean, sizeof clean) == MCM_CODEC_INVALID_HEADER,
              "encode rejects wrong-endian magic, writes nothing");
        CHECK(clean[0] == 0xAA && clean[15] == 0xAA,
              "encode_header left output untouched on invalid header");
    }

    h = BASE_HDR; h.version = 2u;
    CHECK(mcm_validate_header(&h) == MCM_CODEC_INVALID_HEADER, "version 2");
    h = BASE_HDR; h.version = 0u;
    CHECK(mcm_validate_header(&h) == MCM_CODEC_INVALID_HEADER, "version 0");

    h = BASE_HDR; h.request_id = 0u;
    CHECK(mcm_validate_header(&h) == MCM_CODEC_INVALID_HEADER, "request_id 0");
    h = BASE_HDR; h.request_id = 0xFFFFFFFFu;
    CHECK(mcm_validate_header(&h) == MCM_CODEC_OK, "request_id max OK");

    h = BASE_HDR; h.payload_length = 4097u;
    CHECK(mcm_validate_header(&h) == MCM_CODEC_INVALID_HEADER, "payload 4097");

    /* flags 矩阵：只允许 0 / 1 / 3 */
    {
        unsigned f;
        for (f = 0u; f <= 0xFFFFu; f++) {
            mcm_header hh = BASE_HDR;
            hh.flags = (uint16_t)f;
            mcm_codec_result r = mcm_validate_header(&hh);
            int want_ok = (f == MCM_FLAGS_REQUEST || f == MCM_FLAGS_SUCCESS ||
                           f == MCM_FLAGS_FAILURE);
            if (want_ok) {
                CHECK(r == MCM_CODEC_OK, "flags legal accepted");
                CHECK(mcm_encode_header(&hh, wire, sizeof wire) == MCM_CODEC_OK,
                      "legal flags encode");
                CHECK(mcm_decode_header(wire, sizeof wire, &o) == MCM_CODEC_OK &&
                          o.flags == (uint16_t)f, "flags wire roundtrip");
            } else {
                CHECK(r == MCM_CODEC_INVALID_HEADER, "illegal flags rejected");
                FILL_POISON(wire, sizeof wire);
                CHECK(mcm_encode_header(&hh, wire, sizeof wire) ==
                          MCM_CODEC_INVALID_HEADER, "illegal flags encode");
                CHECK(wire[0] == 0xAA, "illegal flags -> output untouched");
            }
        }
    }
    /* ERROR 不能单独出现（0x0002 已在上面矩阵里被拒），0x0003 必须接受 */
    h = BASE_HDR; h.flags = MCM_FLAG_ERROR;
    CHECK(mcm_validate_header(&h) == MCM_CODEC_INVALID_HEADER,
          "ERROR without RESPONSE rejected");
    h = BASE_HDR; h.flags = MCM_FLAGS_FAILURE; h.message_type = MCM_MSG_ERROR_RESPONSE;
    CHECK(mcm_validate_header(&h) == MCM_CODEC_OK, "FAILURE+ERROR type OK");

    /* request_id 的四字节必须全部保留；消息头没有 reserved 字节。 */
    {
        mcm_header hh = BASE_HDR;
        uint8_t w[MCM_HEADER_SIZE];
        mcm_header back;
        hh.request_id = UINT32_C(0x1234ABCD);
        CHECK(mcm_encode_header(&hh, w, sizeof w) == MCM_CODEC_OK, "enc base");
        CHECK(w[8] == 0x12 && w[9] == 0x34 && w[10] == 0xAB && w[11] == 0xCD,
              "all request_id bytes preserved");
        CHECK(w[12] == 0 && w[13] == 0 && w[14] == 0 && w[15] == 0x30,
              "payload_length 48 at 12..15");
        w[10] = 0xDE; w[11] = 0xAD;
        CHECK(mcm_decode_header(w, sizeof w, &back) == MCM_CODEC_OK,
              "decode full request_id");
        CHECK(back.request_id == UINT32_C(0x1234DEAD) && back.payload_length == 48,
              "changing bytes 10..11 changes request_id");
        /* decode_header 不做语义检查，调用方可据原始字段生成错误响应。 */
        w[4] = 2;
        CHECK(mcm_decode_header(w, sizeof w, &back) == MCM_CODEC_OK && back.version == 2,
              "decode preserves unsupported version");
        CHECK(mcm_validate_header(&back) == MCM_CODEC_INVALID_HEADER,
              "validate rejects unsupported version");
    }
    /* 未知 message_type 属于 dispatcher 的事：validate_header 不管 */
    h = BASE_HDR; h.message_type = 0x42u;
    CHECK(mcm_validate_header(&h) == MCM_CODEC_OK,
          "unknown type is dispatcher's job, not validate_header's");
    /* 最大合法帧长度常量自检 */
    CHECK(MCM_MAX_FRAME_SIZE == 4112u, "MCM_MAX_FRAME_SIZE == 4112");
    CHECK(MCM_ERROR_MAX_PAYLOAD_SIZE == 259u, "error max payload 259");
    CHECK(MCM_LOGIN_REQUEST_SIZE == 48u && MCM_LOGIN_SUCCESS_SIZE == 8u,
          "payload size constants");
    CHECK(MCM_TCP_PORT == 24020u && MCM_UDP_PORT == 24021u, "port constants");
#undef BASE_HDR
}

/* Regression cases found during the first A/B handoff. */
static void t_handoff_regressions(void) {
    uint8_t wire[MCM_ERROR_MAX_PAYLOAD_SIZE];
    mcm_login_request request, decoded;
    mcm_error_response error, error_out;
    size_t n;

    for (unsigned field = 0; field < 2; field++) {
        request = make_req("demo_seller", "demo123");
        if (field == 0) memset(request.student_id, 0, sizeof request.student_id);
        else memset(request.password, 0, sizeof request.password);
        FILL_POISON(wire, sizeof wire);
        CHECK_UNTOUCHED(mcm_encode_login_request(&request, wire, sizeof wire),
                        wire, sizeof wire, "empty login field encode unchanged");
        memcpy(wire, request.student_id, MCM_STUDENT_ID_SIZE);
        memcpy(wire + MCM_LOGIN_OFFSET_PASSWORD, request.password, MCM_PASSWORD_SIZE);
        memset(&decoded, 0xAA, sizeof decoded);
        CHECK(mcm_decode_login_request(wire, MCM_LOGIN_REQUEST_SIZE, &decoded) ==
              MCM_CODEC_INVALID_PAYLOAD, "empty login field decode rejected");
        CHECK_UNTOUCHED(mcm_decode_login_request(wire, MCM_LOGIN_REQUEST_SIZE, &decoded),
                        &decoded, sizeof decoded, "empty field decode unchanged");
    }

    /* Replacing the first terminator with a valid character extends the string. */
    request = make_req("demo_sellerX", "demo123Y");
    CHECK(mcm_encode_login_request(&request, wire, sizeof wire) == MCM_CODEC_OK,
          "extended nonempty login fields valid");
    CHECK(mcm_decode_login_request(wire, MCM_LOGIN_REQUEST_SIZE, &decoded) == MCM_CODEC_OK,
          "extended fields decode");
    CHECK(strcmp(decoded.student_id, "demo_sellerX") == 0 &&
          strcmp(decoded.password, "demo123Y") == 0, "extended fields preserved");

    error = make_err(MCM_STATUS_INVALID_MESSAGE, "abc");
    for (size_t i = 0; i < 3; i++) {
        mcm_error_response bad = error;
        memset(bad.message + i, 0, 4 - i);
        FILL_POISON(wire, sizeof wire); n = 0xBAD;
        CHECK(mcm_encode_error_response(&bad, wire, sizeof wire, &n) ==
              MCM_CODEC_INVALID_PAYLOAD, "embedded/trailing NUL rejected");
        CHECK_UNTOUCHED(mcm_encode_error_response(&bad, wire, sizeof wire, &n),
                        wire, sizeof wire, "invalid error text output unchanged");
        CHECK(n == 0xBAD, "invalid error text size unchanged");
    }

    /* Both directions enforce the same byte range, including NUL/DEL/non-ASCII. */
    for (unsigned c = 0; c <= 255; c++) {
        error = make_err(MCM_STATUS_INVALID_MESSAGE, "a");
        error.message[0] = (char)c;
        mcm_codec_result want = c >= 0x20 && c <= 0x7E ?
            MCM_CODEC_OK : MCM_CODEC_INVALID_PAYLOAD;
        CHECK(mcm_encode_error_response(&error, wire, sizeof wire, &n) == want,
              "error encoder ASCII range");
        wire[0] = 0x03; wire[1] = 0xE9; wire[2] = 0x42; wire[3] = 1;
        wire[4] = (uint8_t)c;
        CHECK(mcm_decode_error_response(wire, 5, &error_out) == want,
              "error decoder ASCII range");
    }

    /* Every legal length, including empty text and 255 bytes, roundtrips. */
    for (size_t length = 0; length <= MCM_ERROR_TEXT_MAX_LENGTH; length++) {
        memset(&error, 0, sizeof error);
        error.status_code = MCM_STATUS_INTERNAL_ERROR;
        error.original_type = 0xFE;
        error.message_length = (uint8_t)length;
        memset(error.message, '~', length);
        CHECK(mcm_encode_error_response(&error, wire, sizeof wire, &n) == MCM_CODEC_OK,
              "error length encode");
        CHECK(n == MCM_ERROR_PREFIX_SIZE + length, "error exact wire size");
        CHECK(mcm_decode_error_response(wire, n, &error_out) == MCM_CODEC_OK,
              "error length decode");
        CHECK(error_out.message_length == length && error_out.original_type == 0xFE &&
              memcmp(error.message, error_out.message, length + 1) == 0,
              "error text and host terminator preserved");
    }
    for (size_t length = 0; length < MCM_ERROR_PREFIX_SIZE; length++) {
        memset(&error_out, 0xAA, sizeof error_out);
        CHECK(mcm_decode_error_response(wire, length, &error_out) ==
              MCM_CODEC_INVALID_PAYLOAD, "short error is invalid payload");
        CHECK_UNTOUCHED(mcm_decode_error_response(wire, length, &error_out),
                        &error_out, sizeof error_out, "short error leaves output unchanged");
    }

    /* All three pointer arguments are independent, including the size output. */
    {
        union { mcm_error_response value; size_t size; } input;
        union { uint8_t bytes[MCM_ERROR_MAX_PAYLOAD_SIZE]; size_t size; } output;
        memset(&input, 0, sizeof input);
        input.value = make_err(MCM_STATUS_INVALID_MESSAGE, "bad");
        memset(&output, 0xAA, sizeof output);
        CHECK_UNTOUCHED(mcm_encode_error_response(&input.value, output.bytes,
                        sizeof output.bytes, &input.size), &input, sizeof input,
                        "size output cannot alias input");
        CHECK_UNTOUCHED(mcm_encode_error_response(&input.value, output.bytes,
                        sizeof output.bytes, &output.size), &output, sizeof output,
                        "size output cannot alias wire output");
        CHECK_UNTOUCHED(mcm_encode_error_response(&input.value, output.bytes,
                        sizeof output.bytes, NULL), &output, sizeof output,
                        "NULL size output leaves wire unchanged");
    }
}

int main(void) {
    printf("MUST Campus Market — protocol codec tests\n");
    t_golden();
    t_roundtrip();
    t_bad_padding();
    t_length_edges();
    t_null_args();
    t_capacity_and_no_side_effects();
    t_charset();
    t_header_matrix();
    t_handoff_regressions();
    printf("\n==== protocol tests: %d/%d passed, %d failed ====\n",
           g_total - g_fail, g_total, g_fail);
    return g_fail != 0 ? 1 : 0;
}
