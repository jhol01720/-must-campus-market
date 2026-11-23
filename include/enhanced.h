#ifndef MCM_ENHANCED_H
#define MCM_ENHANCED_H
#include <stddef.h>
#include <stdint.h>
#define MCM_MSG_IMAGE_REGISTER 0x30u
#define MCM_MSG_POST_PHOTOS 0x31u
#define MCM_MSG_IMAGE_INFO 0x32u
#define MCM_MSG_LIST_ENHANCED 0x33u
#define MCM_MSG_IMAGE_DISCARD 0x34u
#define MCM_MSG_WISH_CREATE 0x40u
#define MCM_MSG_WISH_LIST 0x41u
#define MCM_MSG_WISH_ENABLE 0x42u
#define MCM_MSG_NOTICE_LIST 0x43u
#define MCM_MSG_NOTICE_CLOSE 0x44u
#include "market.h"
#define MCM_MSG_WEB_OFFER 0x50u
#define MCM_MSG_AGREE_OFFER 0x51u
#define MCM_MSG_THREAD 0x52u
#define MCM_MSG_SEND_TEXT 0x53u
#define MCM_MSG_BUYER_FINISH 0x54u
#define MCM_MSG_INQUIRE 0x55u
#define MCM_MSG_SET_PRICE 0x56u
#define MCM_MSG_AGREE_PRICE 0x57u
#define MCM_MSG_CANCEL_HANDOFF 0x58u
#define MCM_MSG_RELIST 0x59u
#define MCM_MSG_THREAD_TERMS 0x5Au
#define MCM_MSG_DEAL_OFFERS 0x5Bu
#define MCM_MSG_DEAL_TRADES 0x5Cu
#define MCM_MSG_REGISTER 0x60u
/* User IDs 1..21 remain reserved for course fixtures. */
#define MCM_FIRST_LOCAL_USER 22u
#define MCM_LOCAL_ACCOUNTS 64u
#define MCM_USER_MAX (MCM_FIRST_LOCAL_USER + MCM_LOCAL_ACCOUNTS - 1u)
#define MCM_ACCOUNT_WIRE_SIZE 64u
typedef struct {
    char username[16];
    uint8_t salt[16], verifier[32];
} mcm_local_account;
#define MCM_DEAL_MANAGED 4u
#define MCM_SELLER_AGREES 1u
#define MCM_BUYER_AGREES 2u
#define MCM_BOTH_AGREE 7u
#define MCM_MAX_MESSAGES 2048u
#define MCM_MESSAGE_WIRE_SIZE 280u
typedef struct {
    uint32_t offer_id, sender_id;
    uint8_t nonce[16];
    char text[256];
} mcm_message;
#define MCM_MAX_IMAGES 4096u
#define MCM_MAX_WISHES 336u
#define MCM_MAX_NOTICES (21u * 1024u)
#define MCM_IMAGE_REF_SIZE 33u
#define MCM_WISH_WIRE_SIZE 84u
#define MCM_NOTICE_WIRE_SIZE 80u
#define MCM_IMAGE_WIRE_SIZE 44u
#define MCM_ENHANCED_ITEM_SIZE 436u
#define MCM_EXTENSION_MAX (24u+MCM_ACCOUNT_WIRE_SIZE*MCM_LOCAL_ACCOUNTS+44u*MCM_MAX_IMAGES+84u*MCM_MAX_WISHES+80u*MCM_MAX_NOTICES+5u*MCM_MAX_OFFERS+4u+MCM_MESSAGE_WIRE_SIZE*MCM_MAX_MESSAGES)
typedef struct { char ref[33]; uint8_t position; uint32_t user_id, item_id; } mcm_image_ref;
typedef struct { uint32_t rule_id,user_id,max_price,start_item_id; uint8_t enabled; char keywords[64]; } mcm_wish;
typedef struct { uint32_t notification_id,user_id,item_id; uint8_t closed,count; uint32_t rules[16]; } mcm_notice;
typedef struct {
    mcm_image_ref images[MCM_MAX_IMAGES]; size_t image_count;
    mcm_wish wishes[MCM_MAX_WISHES]; size_t wish_count;
    mcm_notice notices[MCM_MAX_NOTICES]; size_t notice_count;
    uint32_t last_rule_id,last_notice_id;
    uint8_t agreements[MCM_MAX_OFFERS]; /* Indexed by append-only offer slot. */
    uint8_t has_deals, has_negotiation;
    uint32_t price_versions[MCM_MAX_OFFERS];
    mcm_message messages[MCM_MAX_MESSAGES];
    size_t message_count;
    mcm_local_account accounts[MCM_LOCAL_ACCOUNTS];
    size_t account_count;
    uint64_t revision; /* Runtime change marker, reset on load; never serialized. */
} mcm_enhanced;
#endif
