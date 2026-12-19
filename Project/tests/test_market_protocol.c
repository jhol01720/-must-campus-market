#include "protocol.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static void unit_checks(void) {
    mcm_post_item_request q = {{0}, {0}, 1}, saved;
    uint8_t wire[4096], before[4096];
    strcpy(q.title, "显示器");
    memset(wire, 0xa5, sizeof wire); memcpy(before, wire, sizeof wire);
    assert(mcm_encode_post_item_request(NULL, wire, sizeof wire) == MCM_CODEC_INVALID_ARGUMENT);
    assert(mcm_encode_post_item_request(&q, NULL, sizeof wire) == MCM_CODEC_INVALID_ARGUMENT);
    assert(mcm_encode_post_item_request(&q, wire, 323) == MCM_CODEC_BUFFER_TOO_SMALL);
    assert(!memcmp(wire, before, sizeof wire));
    assert(mcm_encode_post_item_request(&q, (uint8_t *)&q, sizeof q) == MCM_CODEC_INVALID_ARGUMENT);
    assert(mcm_decode_post_item_request((uint8_t *)&q, 324, &q) == MCM_CODEC_INVALID_ARGUMENT);
    assert(mcm_encode_post_item_request(&q, wire, sizeof wire) == MCM_CODEC_OK);
    assert(!memcmp(wire, "\xe6\x98\xbe\xe7\xa4\xba\xe5\x99\xa8", 9));
    assert(wire[320] == 0 && wire[321] == 0 && wire[322] == 0 && wire[323] == 1);
    memset(&saved, 0xa5, sizeof saved); q = saved;
    for (size_t n = 0; n < 324; n++) {
        assert(mcm_decode_post_item_request(wire, n, &q) == MCM_CODEC_INVALID_PAYLOAD);
        assert(!memcmp(&q, &saved, sizeof q));
    }
    mcm_item_page page = {0}; size_t size = 999;
    assert(mcm_encode_item_page(&page, wire, sizeof wire, &size) == MCM_CODEC_OK && size == 8);
    for (unsigned i = 0; i < 8; i++) assert(wire[i] == 0);
    size = 999; memcpy(before, wire, sizeof wire);
    assert(mcm_encode_item_page(&page, wire, 7, &size) == MCM_CODEC_BUFFER_TOO_SMALL && size == 999);
    assert(!memcmp(wire, before, sizeof wire));
    assert(mcm_encode_item_page(&page, wire, sizeof wire, NULL) == MCM_CODEC_INVALID_ARGUMENT);
    assert(mcm_encode_item_page(&page, wire, sizeof wire, (size_t *)wire) == MCM_CODEC_INVALID_ARGUMENT);
    assert(mcm_encode_item_page(&page, (uint8_t *)&page, sizeof page, &size) == MCM_CODEC_INVALID_ARGUMENT);
    page.count = 11;
    assert(mcm_encode_item_page(&page, wire, sizeof wire, &size) == MCM_CODEC_INVALID_PAYLOAD);
    assert(!memcmp(wire, before, sizeof wire) && size == 999);
    mcm_error_response e = {0}, e2;
    for (unsigned code = 2001; code <= 2006; code++) {
        e.status_code = (uint16_t)code; e.original_type = MCM_MSG_POST_ITEM;
        assert(mcm_encode_error_response(&e, wire, sizeof wire, &size) == MCM_CODEC_OK);
        assert(mcm_decode_error_response(wire, size, &e2) == MCM_CODEC_OK && e2.status_code == code);
    }
    puts("market codec unit checks passed");
}

/* Independent Python vectors drive this compiled C codec. Successful payloads
 * must round-trip byte-for-byte; failed decodes must preserve every output byte. */
#define ROUNDTRIP(name, encode_call) do { \
    mcm_##name value, saved; memset(&value, 0xa5, sizeof value); memcpy(&saved, &value, sizeof value); \
    result = mcm_decode_##name(input, size, &value); \
    if (result != MCM_CODEC_OK) { assert(!memcmp(&value, &saved, sizeof value)); break; } \
    assert((encode_call) == MCM_CODEC_OK); \
} while (0)
#define FIXED(name) ROUNDTRIP(name, mcm_encode_##name(&value, output, sizeof output))
#define PAGE(name) ROUNDTRIP(name, mcm_encode_##name(&value, output, sizeof output, &out_size))

static void vectors(void) {
    char line[17000];
    while (fgets(line, sizeof line, stdin)) {
        unsigned kind, flags; int start = 0;
        assert(sscanf(line, "%u %u %n", &kind, &flags, &start) == 2);
        char *hex = line + start; size_t digits = strcspn(hex, "\r\n");
        assert(digits % 2 == 0 && digits <= 8192);
        size_t size = digits / 2, out_size = size;
        uint8_t input[4096], output[4096];
        for (size_t i = 0; i < size; i++) {
            unsigned byte; assert(sscanf(hex + i * 2, "%2x", &byte) == 1); input[i] = (uint8_t)byte;
        }
        mcm_codec_result result = MCM_CODEC_INVALID_PAYLOAD;
        if (flags == 3 && kind == 127) {
            ROUNDTRIP(error_response, mcm_encode_error_response(&value, output, sizeof output, &out_size));
        } else if (flags == 0) {
            switch (kind) {
            case 16: FIXED(post_item_request); break;
            case 17: FIXED(list_items_request); break;
            case 32: FIXED(make_offer_request); break;
            case 33: case 34: FIXED(offer_id_request); break;
            case 35: FIXED(trade_id_request); break;
            case 36: FIXED(list_offers_request); break;
            case 37: FIXED(list_trades_request); break;
            default: break;
            }
        } else if (flags == 1) {
            switch (kind) {
            case 16: FIXED(item); break;
            case 17: PAGE(item_page); break;
            case 32: case 34: FIXED(offer); break;
            case 33: case 35: FIXED(trade); break;
            case 36: PAGE(offer_page); break;
            case 37: PAGE(trade_page); break;
            default: break;
            }
        }
        if (result != MCM_CODEC_OK) { puts("INVALID"); continue; }
        assert(out_size == size && !memcmp(input, output, size));
        for (size_t i = 0; i < out_size; i++) printf("%02x", output[i]);
        putchar('\n');
    }
}
int main(int argc, char **argv) {
    if (argc == 2 && !strcmp(argv[1], "--vectors")) vectors();
    else unit_checks();
    return 0;
}
