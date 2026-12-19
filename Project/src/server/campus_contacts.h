#ifndef CAMPUS_CONTACTS_H
#define CAMPUS_CONTACTS_H
#include "campus_db.h"
int campus_contacts_schema(sqlite3 *);
uint16_t campus_contact_new_thread(sqlite3 *,uint32_t actor,uint32_t seller);
int campus_contact_set_block(sqlite3 *,uint32_t actor,uint32_t other,int blocked);
/* Run before appending a new ordinary message, inside its transaction.
 * COOLDOWN persists the deadline even though no message is delivered. */
uint16_t campus_contact_delivery(sqlite3 *,uint32_t sender,uint32_t recipient,const uint8_t *text);
uint16_t campus_contacts(market_store *,uint32_t,const mcm_header *,const uint8_t *,uint8_t *,size_t *);
int campus_freeze_agreement(sqlite3 *,const market_store *,const mcm_trade *);
int campus_handoff_time(sqlite3 *,uint32_t trade);
int campus_return_route(sqlite3 *,uint32_t trade);
#endif
