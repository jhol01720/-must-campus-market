#include "frame.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "fixtures/login/vectors.h"

int main(void) {
    mcm_frame_reader reader;
    mcm_frame out;
    size_t consumed;
    /* Every split, including an empty first fragment and header boundary. */
    for (size_t split = 0; split < sizeof GOLDEN_REQ_OK; split++) {
        mcm_frame_reader_init(&reader);
        memset(&out, 0xAA, sizeof out);
        assert(mcm_frame_feed(&reader, GOLDEN_REQ_OK, split, &consumed, &out) == MCM_FRAME_MORE);
        assert(consumed == split && out.payload[0] == 0xAA);
        assert(mcm_frame_feed(&reader, GOLDEN_REQ_OK + split, sizeof GOLDEN_REQ_OK - split,
                             &consumed, &out) == MCM_FRAME_READY);
        assert(consumed == sizeof GOLDEN_REQ_OK - split);
        assert(out.header.request_id == 42 && out.header.payload_length == 48);
        assert(memcmp(out.payload, GOLDEN_REQ_OK + 16, 48) == 0);
        assert(reader.used == 0 && reader.target == 16);
    }
    mcm_frame_reader_init(&reader);
    for (size_t i = 0; i < sizeof GOLDEN_RESP_OK; i++) {
        assert(mcm_frame_feed(&reader, GOLDEN_RESP_OK + i, 1, &consumed, &out) ==
               (i + 1 == sizeof GOLDEN_RESP_OK ? MCM_FRAME_READY : MCM_FRAME_MORE));
        assert(consumed == 1);
    }
    uint8_t coalesced[sizeof GOLDEN_REQ_OK + sizeof GOLDEN_RESP_OK + 5];
    memcpy(coalesced, GOLDEN_REQ_OK, sizeof GOLDEN_REQ_OK);
    memcpy(coalesced + sizeof GOLDEN_REQ_OK, GOLDEN_RESP_OK, sizeof GOLDEN_RESP_OK);
    memcpy(coalesced + sizeof GOLDEN_REQ_OK + sizeof GOLDEN_RESP_OK, GOLDEN_REQ_OK, 5);
    size_t offset = 0;
    mcm_frame_reader_init(&reader);
    assert(mcm_frame_feed(&reader, coalesced, sizeof coalesced, &consumed, &out) == MCM_FRAME_READY);
    assert(consumed == sizeof GOLDEN_REQ_OK); offset += consumed;
    assert(mcm_frame_feed(&reader, coalesced + offset, sizeof coalesced - offset,
                         &consumed, &out) == MCM_FRAME_READY);
    assert(consumed == sizeof GOLDEN_RESP_OK); offset += consumed;
    assert(mcm_frame_feed(&reader, coalesced + offset, sizeof coalesced - offset,
                         &consumed, &out) == MCM_FRAME_MORE);
    assert(consumed == 5 && reader.used == 5);
    assert(mcm_frame_feed(&reader, GOLDEN_REQ_OK + 5, sizeof GOLDEN_REQ_OK - 5,
                         &consumed, &out) == MCM_FRAME_READY);

    for (unsigned invalid = 0; invalid < 5; invalid++) {
        uint8_t bytes[64]; memcpy(bytes, GOLDEN_REQ_OK, sizeof bytes);
        if (invalid == 0) bytes[0] = 0;
        if (invalid == 1) bytes[4] = 2;
        if (invalid == 2) bytes[7] = 2;
        if (invalid == 3) memset(bytes + 8, 0, 4);
        if (invalid == 4) { bytes[14] = 0x10; bytes[15] = 1; }
        mcm_frame_reader_init(&reader);
        assert(mcm_frame_feed(&reader, bytes, sizeof bytes, &consumed, &out) == MCM_FRAME_INVALID);
        assert(consumed == 16 && reader.used == 16); /* no payload accepted */
        assert(mcm_frame_feed(&reader, GOLDEN_REQ_OK, 64, &consumed, &out) == MCM_FRAME_INVALID);
        assert(consumed == 0);
    }
    uint8_t max_frame[MCM_MAX_FRAME_SIZE];
    mcm_header header = {MCM_PROTOCOL_MAGIC, 1, 0x42, 0, 1, MCM_MAX_PAYLOAD_SIZE};
    assert(mcm_encode_header(&header, max_frame, sizeof max_frame) == MCM_CODEC_OK);
    memset(max_frame + 16, 'x', MCM_MAX_PAYLOAD_SIZE);
    mcm_frame_reader_init(&reader);
    assert(mcm_frame_feed(&reader, max_frame, sizeof max_frame, &consumed, &out) == MCM_FRAME_READY);
    assert(consumed == sizeof max_frame && out.payload[4095] == 'x');
    header.payload_length = 0;
    assert(mcm_encode_header(&header, max_frame, sizeof max_frame) == MCM_CODEC_OK);
    assert(mcm_frame_feed(&reader, max_frame, 16, &consumed, &out) == MCM_FRAME_READY);
    assert(out.header.payload_length == 0);
    assert(mcm_frame_feed(&reader, NULL, 0, &consumed, &out) == MCM_FRAME_MORE);
    assert(mcm_frame_feed(&reader, NULL, 1, &consumed, &out) == MCM_FRAME_INVALID_ARGUMENT);
    /* Referenced to keep this shared generated header warning-free. */
    assert(GOLDEN_REQ_BADPW[5] == 1 && GOLDEN_ERR_BADPW[5] == 127 &&
           GOLDEN_ERR_DUP[5] == 127 && GOLDEN_REQ_BAD_PADDING[31] == 'X' &&
           GOLDEN_ERR_BAD_PADDING[5] == 127);
    puts("PASS frame: every split, byte fragments, coalescing, trailing fragments, header rejection, 4096 boundary");
    return 0;
}
