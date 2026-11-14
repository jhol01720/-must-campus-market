#ifndef MCM_FRAME_H
#define MCM_FRAME_H

#include "protocol.h"

typedef struct {
    mcm_header header;
    uint8_t payload[MCM_MAX_PAYLOAD_SIZE];
} mcm_frame;

typedef struct {
    uint8_t bytes[MCM_MAX_FRAME_SIZE];
    size_t used;
    size_t target;
    int failed;
} mcm_frame_reader;

typedef enum {
    MCM_FRAME_INVALID_ARGUMENT = -2,
    MCM_FRAME_INVALID = -1,
    MCM_FRAME_MORE = 0,
    MCM_FRAME_READY = 1
} mcm_frame_result;

void mcm_frame_reader_init(mcm_frame_reader *reader);
/* Initialize first. Consumes at most one frame; feed the unconsumed suffix
 * again to process coalesced frames. No allocation; validates a complete
 * header before accepting payload bytes. Invalid input poisons the reader
 * until reinitialized. out changes only on READY. NULL data requires size=0.
 * Arguments must not alias. Direction/type checks belong to the caller. */
mcm_frame_result mcm_frame_feed(mcm_frame_reader *reader,
    const uint8_t *data, size_t size, size_t *consumed, mcm_frame *out);

#endif
