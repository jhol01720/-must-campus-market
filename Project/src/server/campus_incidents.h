#ifndef MCM_CAMPUS_INCIDENTS_H
#define MCM_CAMPUS_INCIDENTS_H
#include "campus_db.h"
uint16_t campus_incident_tick(market_store *);
int campus_incident_negotiation(sqlite3 *,const mcm_trade *,uint32_t,const uint8_t *,const uint8_t *);
sqlite3_int64 campus_incident_quota(sqlite3 *,uint32_t,uint32_t);
uint16_t campus_incident_handoff(sqlite3 *,const mcm_trade *,uint32_t,int);
int campus_incident_upgrade(sqlite3 *,const market_store *);
int campus_incident_schema(sqlite3 *);
uint16_t campus_incident(market_store *,uint32_t,const mcm_header *,const uint8_t *,uint8_t *,size_t *);
uint16_t campus_publish_guard(sqlite3 *,uint32_t);
uint16_t campus_evidence_media_access(sqlite3 *,uint32_t,const char *,uint32_t);
uint16_t campus_media_cite(sqlite3 *,uint32_t,uint32_t,uint32_t,uint32_t,uint32_t,const char *);
#endif
