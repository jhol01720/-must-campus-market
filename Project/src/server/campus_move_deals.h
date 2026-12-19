#ifndef MCM_CAMPUS_MOVE_DEALS_H
#define MCM_CAMPUS_MOVE_DEALS_H
#include "campus_db.h"

int campus_move_deals_schema(sqlite3 *);
uint16_t campus_move_deals(market_store *,uint32_t,const mcm_header *,const uint8_t *,uint8_t *,size_t *);
uint16_t campus_move_reset_terms(market_store *,uint32_t item);
uint16_t campus_move_guard(const market_store *,uint32_t,const mcm_header *,const uint8_t *);
uint16_t campus_move_check_open(sqlite3 *,uint32_t item);
uint16_t campus_move_meeting_time(sqlite3 *,uint32_t trade,const uint8_t *local_time);
#endif
