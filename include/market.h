#ifndef MCM_MARKET_H
#define MCM_MARKET_H

#include <stdint.h>

/* Stage 1 business state: identity bound to this TCP connection.
 * Both fields are zero before login; neither is a reconnect credential.
 * Item/offer/trade models will be defined with the stage 2 protocol. */
typedef struct {
    uint32_t session_id;
    uint32_t user_id;
} mcm_session;

#endif
