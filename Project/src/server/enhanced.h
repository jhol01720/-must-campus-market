#ifndef MCM_SERVER_ENHANCED_H
#define MCM_SERVER_ENHANCED_H
#include "market_store.h"
int account_exists(const market_store *,uint32_t);
int account_name_valid(const char name[16]);
uint16_t account_create(market_store *,const mcm_login_request *,uint32_t *);
uint16_t account_create_student(market_store *,const char name[16],uint32_t *);
uint16_t account_verify(const market_store *,const mcm_login_request *,uint32_t *);
int enhanced_type(uint8_t type);
uint16_t enhanced_dispatch(market_store *,uint32_t,const mcm_header *,const uint8_t *,uint8_t *,size_t,size_t *);
int wish_keyword_valid(const uint8_t *);
int wish_matches_item(const mcm_wish *,const mcm_item *,uint32_t price);
uint16_t enhanced_match(market_store *,const mcm_item *);
size_t enhanced_wire_size(const market_store *);
int enhanced_encode(const market_store *,uint8_t *,size_t);
int enhanced_decode(market_store *,const uint8_t *,size_t,unsigned version);
uint16_t deal_dispatch(market_store *,uint32_t,const mcm_header *,const uint8_t *,uint8_t *,size_t,size_t *);
int deal_text_valid(const uint8_t *);
#endif
