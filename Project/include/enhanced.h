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
#define MCM_MSG_WISH_CANCEL 0x45u
#define MCM_MSG_WISH_PROMPTS 0x46u
#define MCM_MSG_WISH_DECISION 0x47u
#include "market.h"
#define MCM_MSG_WANTED_NOTE 0x4Bu
#define MCM_MSG_WANTED_NOTES 0x4Cu
#define MCM_MSG_WISH_CARDS 0x49u
#define MCM_MSG_WISH_CARD_SAVE 0x4Au
#define MCM_MSG_ITEM_UNLIST 0x48u
#define MCM_MSG_WEB_OFFER 0x50u
#define MCM_MSG_AGREE_OFFER 0x51u
#define MCM_MSG_THREAD 0x52u
#define MCM_MSG_SEND_TEXT 0x53u
#define MCM_MSG_BUYER_FINISH 0x54u
#define MCM_MSG_INQUIRE 0x55u
#define MCM_MSG_SET_PRICE 0x56u
#define MCM_MSG_AGREE_PRICE 0x57u
#define MCM_MSG_CANCEL_HANDOFF 0x58u
#define MCM_MSG_RESALE_STATUS 0xB4u
#define MCM_MSG_RESALE_PUBLISH 0xB5u
#define MCM_MSG_RESALE_RETURN 0xB6u
#define MCM_MSG_RESALE_RESTORE 0xB7u
#define MCM_MSG_RELIST 0x59u
#define MCM_MSG_THREAD_TERMS 0x5Au
#define MCM_MSG_DEAL_OFFERS 0x5Bu
#define MCM_MSG_DEAL_TRADES 0x5Cu
#define MCM_MSG_AGREE_LISTED 0x5Du
#define MCM_MSG_INCIDENT_ACTION 0x90u
#define MCM_MSG_INCIDENT_SYNC 0x91u
#define MCM_MSG_INCIDENT_READ 0x92u
#define MCM_MSG_INCIDENT_LEGACY 0x93u
#define MCM_MSG_REGISTER 0x60u
#define MCM_CATEGORY_MAX 8u
#define MCM_MSG_EDIT_ITEM 0xB8u
#define MCM_MSG_PROFILE 0xB9u
#define MCM_CATEGORY_SUFFIX_SIZE 8u
#define MCM_MSG_PUBLISH 0x61u
#define MCM_MSG_CATALOG 0x62u
#define MCM_MSG_RECEIPT 0x63u
#define MCM_MSG_ORDER_TERMS 0x64u
#define MCM_MSG_ITEM_DETAIL 0x65u
#define MCM_MSG_CASE 0x66u
#define MCM_MSG_CASE_ACTION 0x67u
#define MCM_MSG_RENTAL_READ 0xB0u
#define MCM_MSG_RENTAL_WRITE 0xB1u
#define MCM_MSG_SAFETY_LIST 0x6Du
#define MCM_MSG_SAFETY_FILE 0x6Eu
#define MCM_MSG_BADGE 0x68u
#define MCM_MSG_DATABASE_ID 0x69u
enum mcm_item_location {
    MCM_LOCATION_UNSPECIFIED = 0,
    MCM_LOCATION_MACAU = 1,
    MCM_LOCATION_ZHUHAI = 2,
    MCM_LOCATION_MACAU_CAMPUS = 3,
    MCM_LOCATION_MACAU_OFFCAMPUS = 4
};
#define MCM_MSG_MEETING 0x6Au
#define MCM_MSG_MEETING_ACTION 0x6Bu
#define MCM_MSG_WANTED_PUBLISH 0x70u
#define MCM_MSG_WANTED_LIST 0x71u
#define MCM_MSG_WANTED_DETAIL 0x72u
#define MCM_MSG_WANTED_RESPOND 0x73u
#define MCM_MSG_WANTED_RESPONSES 0x74u
#define MCM_MSG_WANTED_CHAT 0x75u
#define MCM_MSG_WANTED_CLOSE 0x76u
#define MCM_MSG_WANTED_RECEIPT 0x77u
#define MCM_MSG_MOVE_PUBLISH 0x78u
#define MCM_MSG_MOVE_RENEW 0x79u
#define MCM_MSG_MOVE_DETAIL 0x7Au
#define MCM_MSG_MOVE_RECEIPT 0x7Bu
#define MCM_MSG_MOVE_AGREE 0x7Cu
#define MCM_MSG_MOVE_PICKUP 0x7Du
#define MCM_MSG_MOVE_REMINDERS 0x7Eu
#define MCM_MSG_MOVE_PRIVATE 0x80u
#define MCM_MSG_CONTACT 0xA0u
#define MCM_MSG_CONTACT_BLOCK 0xA1u
#define MCM_MSG_PROMISE 0xA2u
#define MCM_MSG_PROMISE_EDIT 0xA3u
#define MCM_MSG_STOCK_CHECK 0xA5u
#define MCM_MSG_ORDER_PROMISE 0xA4u
#define MCM_MSG_MOVE_ORDER 0x81u
#define MCM_MSG_MEDIA_ACCESS 0x82u
#define MCM_MSG_ATTACHMENT_RECEIPT 0x83u
#define MCM_MSG_ATTACHMENT 0x84u
#define MCM_MSG_MEDIA_COLLECT 0x85u
#define MCM_MSG_MEDIA_VERIFIED 0x86u
#define MCM_MSG_REPORT_COMMIT 0x87u
#define MCM_MSG_REPORT_VERSIONS 0x88u
#define MCM_MSG_ORDER_REPORTS 0x89u
#define MCM_MSG_RETAKE_WRITE 0x8Au
#define MCM_MSG_RETAKE_LIST 0x8Bu
#define MCM_MSG_RETAKE_RECEIPT 0x8Cu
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
