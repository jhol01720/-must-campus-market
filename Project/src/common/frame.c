#include "frame.h"
#include <string.h>

void mcm_frame_reader_init(mcm_frame_reader *reader) {
    if (reader != NULL) {
        memset(reader, 0, sizeof *reader);
        reader->target = MCM_HEADER_SIZE;
    }
}

mcm_frame_result mcm_frame_feed(mcm_frame_reader *reader,
    const uint8_t *data, size_t size, size_t *consumed, mcm_frame *out) {
    mcm_header header;
    if (reader == NULL || consumed == NULL || out == NULL ||
        (data == NULL && size != 0)) return MCM_FRAME_INVALID_ARGUMENT;
    *consumed = 0;
    if (reader->failed) return MCM_FRAME_INVALID;
    if (reader->target < MCM_HEADER_SIZE || reader->target > MCM_MAX_FRAME_SIZE ||
        reader->used >= reader->target) return MCM_FRAME_INVALID_ARGUMENT;
    while (*consumed < size) {
        size_t take = reader->target - reader->used;
        if (take > size - *consumed) take = size - *consumed;
        memcpy(reader->bytes + reader->used, data + *consumed, take);
        reader->used += take;
        *consumed += take;
        if (reader->used < reader->target) return MCM_FRAME_MORE;
        if (mcm_decode_header(reader->bytes, MCM_HEADER_SIZE, &header) != MCM_CODEC_OK ||
            mcm_validate_header(&header) != MCM_CODEC_OK) {
            reader->failed = 1;
            return MCM_FRAME_INVALID;
        }
        reader->target = MCM_HEADER_SIZE + header.payload_length;
        if (reader->used == reader->target) {
            out->header = header;
            memcpy(out->payload, reader->bytes + MCM_HEADER_SIZE, header.payload_length);
            reader->used = 0;
            reader->target = MCM_HEADER_SIZE;
            return MCM_FRAME_READY;
        }
    }
    return MCM_FRAME_MORE;
}
