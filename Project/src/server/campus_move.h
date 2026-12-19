#ifndef MCM_CAMPUS_MOVE_H
#define MCM_CAMPUS_MOVE_H

#include "campus_db.h"

enum { MOVE_LIMIT=8, MOVE_RECEIPT_MAX=14+4*MOVE_LIMIT };

uint32_t move_now(void);
int campus_move_schema(sqlite3 *db);
uint16_t campus_move(market_store *,uint32_t,const mcm_header *,const uint8_t *,uint8_t *,size_t *);

/* Both the comparison and insert run in the transaction owning the business write. */
uint16_t move_replay(sqlite3 *,uint32_t,uint8_t,const uint8_t *,size_t,uint8_t *,size_t *);
int move_save_receipt(sqlite3 *,uint32_t,uint8_t,const uint8_t *,size_t,const uint8_t *,size_t);
size_t move_receipt_body(uint8_t *,uint8_t,uint32_t,uint32_t,uint32_t,const uint32_t *,size_t);
#endif
