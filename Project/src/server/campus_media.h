#ifndef CAMPUS_MEDIA_H
#define CAMPUS_MEDIA_H
#include "campus_db.h"

uint16_t campus_media_ready(sqlite3 *,uint32_t,const char *);
uint16_t campus_media_service(market_store *,uint32_t,const mcm_header *,const uint8_t *,uint8_t *,size_t *);
int campus_media_schema(sqlite3 *);
int campus_media_sync(sqlite3 *,const market_store *before,const market_store *after);
uint16_t campus_media_access(sqlite3 *,uint32_t viewer,const char *ref,uint32_t case_id);
uint16_t campus_media_available(sqlite3 *,const char *ref);
uint16_t campus_media_bind_message(sqlite3 *,uint32_t actor,uint32_t thread,
                                   uint32_t message,const char *ref);
#endif
