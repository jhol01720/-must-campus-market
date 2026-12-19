#ifndef CAMPUS_MEDIA_CHECKS_H
#define CAMPUS_MEDIA_CHECKS_H
#include "campus_db.h"
int campus_checks_schema(sqlite3 *);
int campus_declared(size_t);
int campus_declarations_valid(const uint8_t *,size_t);
int campus_bind_declarations(sqlite3 *,const uint8_t *,size_t);
int campus_freeze_checks(sqlite3 *,uint32_t trade,uint32_t item);
uint16_t campus_insert_message(sqlite3 *,uint32_t,uint32_t,const uint8_t *,const uint8_t *,uint8_t *);
uint16_t campus_checks(market_store *,uint32_t,const mcm_header *,const uint8_t *,uint8_t *,size_t *);
#endif
