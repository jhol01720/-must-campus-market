#ifndef MCM_CAMPUS_DB_H
#define MCM_CAMPUS_DB_H
#include "market_runtime.h"
#include "session.h"
#include <sqlite3.h>

int campus_open(market_store *s, const char *database);
size_t campus_publication_body_size(size_t city_payload_size);
int campus_save(const market_store *before, const market_store *after, const uint8_t *publication, size_t publication_size,
                const uint8_t *result);
uint16_t campus_login(market_store *, session_store *, server_session *, const mcm_login_request *);
uint16_t campus_query(market_store *, uint32_t, const mcm_header *, const uint8_t *,
                      uint8_t *, size_t, size_t *);
uint16_t campus_stock(market_store *,uint32_t,const mcm_header *,const uint8_t *,
                      uint8_t *,size_t,size_t *);
uint16_t campus_meeting(market_store *,uint32_t,const mcm_header *,const uint8_t *,uint8_t *,size_t *);
uint16_t campus_case(market_store *,uint32_t,const mcm_header *,const uint8_t *,uint8_t *,size_t *);
/* Stage the snapshot and its catalog/conversation projections in the caller's transaction. */
int campus_stage_core(const market_store *before, const market_store *after, unsigned city);
void campus_refresh_badges(const market_store *);
int campus_wishes_schema(sqlite3 *);
int campus_stage_wish_prompts(sqlite3 *,const market_store *,const mcm_trade *);
uint16_t campus_wishes(market_store *,uint32_t,const mcm_header *,const uint8_t *,uint8_t *,size_t *);
int campus_rental_schema(sqlite3 *);
uint16_t campus_rental(sqlite3 *,uint32_t,const mcm_header *,const uint8_t *,uint8_t *,size_t *);
int campus_wanted_schema(sqlite3 *);
uint16_t campus_wanted(market_store *,uint32_t,const mcm_header *,const uint8_t *,uint8_t *,size_t *);
int campus_safety_schema(sqlite3 *);
uint16_t campus_safety(market_store *,uint32_t,const mcm_header *,const uint8_t *,uint8_t *,size_t *);
uint16_t campus_resale(market_store *, uint32_t, const mcm_header *, const uint8_t *,
                       uint8_t *, size_t, size_t *);
uint16_t campus_replay(sqlite3 *, uint32_t, const uint8_t *, const uint8_t *, size_t, uint8_t *);
#endif
