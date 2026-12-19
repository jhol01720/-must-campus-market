#include "campus_incidents.h"
#include "campus_media_checks.h"
#include "market_runtime.h"
#include "snapshot.h"
#include "campus_db.h"
#include "campus_media.h"
#include "campus_move_deals.h"
#include "enhanced.h"
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>

int market_udp_open(market_runtime *r, const char *host, uint16_t port, int broadcast) {
    int fd, flags;
    memset(&r->udp_target,0,sizeof r->udp_target);
    r->udp_target.sin_family=AF_INET; r->udp_target.sin_port=htons(port);
    if (inet_pton(AF_INET,host,&r->udp_target.sin_addr)!=1) { errno=EINVAL; return -1; }
    fd=socket(AF_INET,SOCK_DGRAM,0);
    if (fd<0) return -1;
    flags=fcntl(fd,F_GETFL);
    if (flags<0 || fcntl(fd,F_SETFL,flags|O_NONBLOCK)<0 ||
        (broadcast && setsockopt(fd,SOL_SOCKET,SO_BROADCAST,&broadcast,sizeof broadcast)<0)) {
        int saved=errno; (void)close(fd); errno=saved; return -1;
    }
    r->udp_fd=fd; return 0;
}

/* Existing record identity, text and amounts are immutable. Compare the
 * fields that can change, never structure padding, when recognizing a retry. */
static int changed(const market_store *a, const market_store *b) {
    if (a->enhanced.revision!=b->enhanced.revision) return 1;
    if (a->item_count!=b->item_count || a->offer_count!=b->offer_count || a->trade_count!=b->trade_count ||
        a->last_item_id!=b->last_item_id || a->last_offer_id!=b->last_offer_id ||
        a->last_trade_id!=b->last_trade_id || a->last_event_id!=b->last_event_id) return 1;
    for (size_t i=0;i<a->item_count;++i) if (a->items[i].state!=b->items[i].state) return 1;
    for (size_t i=0;i<a->offer_count;++i)
        if (a->offers[i].state!=b->offers[i].state || a->offers[i].trade_id!=b->offers[i].trade_id) return 1;
    for (size_t i=0;i<a->trade_count;++i)
        if (a->trades[i].state!=b->trades[i].state ||
            a->trades[i].seller_confirmed!=b->trades[i].seller_confirmed ||
            a->trades[i].buyer_confirmed!=b->trades[i].buyer_confirmed) return 1;
    return 0;
}

static int read_only(uint8_t type) {
    switch (type) {
#define MCM_QUERY(name, code) case name: { _Static_assert(name==code, "MCM query wire value"); return 1; }
#include "mcm_queries.def"
#undef MCM_QUERY
    default: return 0;
    }
}

uint16_t market_execute(market_store *s, uint32_t user, const mcm_header *h,
                        const uint8_t *payload, uint8_t *response, size_t capacity,
                        size_t *size, int *save_failed, mcm_udp_event *event) {
    market_store *candidate;
    uint8_t reply[MCM_MAX_FRAME_SIZE], check[MCM_UDP_EVENT_SIZE];
    size_t n;
    uint16_t status;
    mcm_udp_event e={0};
    *save_failed=0;
    sqlite3 *db=s->runtime ? s->runtime->db : NULL;
    const uint8_t *publication=NULL;
    size_t publication_size=0;
    mcm_header nested=*h;
    *event=e;
    if (db) {
        if ((h->message_type==MCM_MSG_IMAGE_DISCARD || h->message_type==MCM_MSG_IMAGE_INFO) &&
            h->payload_length==33 && !payload[32]) {
            if(!user) return MCM_STATUS_UNAUTHORIZED;
            status=h->message_type==MCM_MSG_IMAGE_DISCARD ? campus_media_available(db,(const char *)payload)
                : campus_media_access(db,user,(const char *)payload,0);
            if(status) return status;
        }
        status=campus_incident_tick(s);
        if (status) return status;
        status=campus_move_guard(s,user,h,payload);
        if (status) return status;
    }
    if (db && h->message_type>=MCM_MSG_RESALE_STATUS && h->message_type<=MCM_MSG_RESALE_RESTORE) {
        uint32_t previous=s->last_event_id;
        status=campus_resale(s,user,h,payload,response,capacity,size);
        if (!status && previous!=s->last_event_id && h->message_type==MCM_MSG_RESALE_PUBLISH) {
            const mcm_item *item=&s->items[s->item_count-1];
            if (item->price_cents && !item->expected_max_cents) {
                event->type=MCM_EVENT_NEW_ITEM;
                event->event_id=s->last_event_id;
                event->item_id=item->item_id;
                event->seller_id=item->seller_id;
                event->price_cents=item->price_cents;
                memcpy(event->title,item->title,sizeof event->title);
            }
        }
        return status;
    }
    if (db && ((h->message_type>=MCM_MSG_MOVE_PUBLISH && h->message_type<=MCM_MSG_MOVE_REMINDERS) ||
               h->message_type==MCM_MSG_MOVE_PRIVATE || h->message_type==MCM_MSG_MOVE_ORDER)) {
        s->runtime->move_row_error[0]=0;
        return campus_query(s,user,h,payload,response,capacity,size);
    }
    if (db && ((h->message_type>=MCM_MSG_WANTED_PUBLISH && h->message_type<=MCM_MSG_WANTED_RECEIPT) || h->message_type==MCM_MSG_WANTED_NOTE || h->message_type==MCM_MSG_WANTED_NOTES)) {
        size_t previous=s->item_count;
        status=campus_query(s,user,h,payload,response,capacity,size);
        if (!status && previous<s->item_count) {
            const mcm_item *item=&s->items[previous];
            if (item->price_cents && !item->expected_max_cents) {
                event->type=MCM_EVENT_NEW_ITEM;
                event->event_id=s->last_event_id;
                event->item_id=item->item_id;
                event->seller_id=item->seller_id;
                event->price_cents=item->price_cents;
                memcpy(event->title,item->title,sizeof event->title);
            }
        }
        return status;
    }
    if (db && ((h->message_type>=MCM_MSG_WISH_CANCEL && h->message_type<=MCM_MSG_WISH_DECISION) ||
               h->message_type==MCM_MSG_WISH_CARDS || h->message_type==MCM_MSG_WISH_CARD_SAVE))
        return campus_query(s,user,h,payload,response,capacity,size);
    if (db && h->message_type>=MCM_MSG_CONTACT && h->message_type<=MCM_MSG_STOCK_CHECK)
        return campus_query(s,user,h,payload,response,capacity,size);
    if (db && h->message_type>=MCM_MSG_INCIDENT_ACTION && h->message_type<=MCM_MSG_INCIDENT_LEGACY)
        return campus_query(s,user,h,payload,response,capacity,size);
    if (db && (h->message_type==MCM_MSG_RENTAL_READ || h->message_type==MCM_MSG_RENTAL_WRITE))
        return campus_query(s,user,h,payload,response,capacity,size);
    if (db && h->message_type==MCM_MSG_REGISTER) return MCM_STATUS_FORBIDDEN;
    if (db && (h->message_type==MCM_MSG_EDIT_ITEM || h->message_type==MCM_MSG_PROFILE || (h->message_type>=MCM_MSG_CATALOG && h->message_type<=MCM_MSG_DATABASE_ID) ||
               h->message_type==MCM_MSG_MEETING || h->message_type==MCM_MSG_MEETING_ACTION ||
               h->message_type==MCM_MSG_SAFETY_LIST || h->message_type==MCM_MSG_SAFETY_FILE ||
               h->message_type==MCM_MSG_THREAD || h->message_type==MCM_MSG_THREAD_TERMS ||
               h->message_type==MCM_MSG_SEND_TEXT || h->message_type==MCM_MSG_ATTACHMENT || h->message_type==MCM_MSG_ATTACHMENT_RECEIPT || h->message_type==MCM_MSG_MEDIA_ACCESS ||
               h->message_type==MCM_MSG_MEDIA_VERIFIED || h->message_type==MCM_MSG_MEDIA_COLLECT))
        return campus_query(s,user,h,payload,response,capacity,size);
    if (db && h->message_type>=MCM_MSG_REPORT_COMMIT && h->message_type<=MCM_MSG_RETAKE_RECEIPT)
        return campus_query(s,user,h,payload,response,capacity,size);
    if (db && h->message_type==MCM_MSG_PUBLISH) {
        if (!user) return MCM_STATUS_UNAUTHORIZED;
        publication_size=h->payload_length>=16 ? h->payload_length-16 : 0;
        size_t body_size=campus_publication_body_size(publication_size);
        if (!body_size || payload[16]>MCM_LOCATION_MACAU_OFFCAMPUS || capacity<MCM_MAX_FRAME_SIZE)
            return MCM_STATUS_INVALID_MESSAGE;
        if (publication_size!=body_size+1) {
            const uint8_t *suffix=payload+17+body_size;
            const uint8_t reserved[MCM_CATEGORY_SUFFIX_SIZE-1]={0};
            if (!suffix[0] || suffix[0]>MCM_CATEGORY_MAX || memcmp(suffix+1,reserved,sizeof reserved))
                return MCM_STATUS_INVALID_MESSAGE;
        }
        status=campus_replay(db,user,payload,payload+16,publication_size,response+MCM_HEADER_SIZE);
        if (!status) {
            nested.flags=MCM_FLAGS_SUCCESS; nested.payload_length=336;
            if (mcm_encode_header(&nested,response,capacity)!=MCM_CODEC_OK) return MCM_STATUS_INTERNAL_ERROR;
            *size=MCM_HEADER_SIZE+336; return 0;
        }
        if (status!=MCM_STATUS_NOT_FOUND) return status;
        publication=payload;
        nested.message_type=MCM_MSG_POST_PHOTOS; nested.payload_length=(uint32_t)body_size;
        payload+=17;
        if (campus_declared(nested.payload_length)) {
            if (!campus_declarations_valid(payload,nested.payload_length)) return MCM_STATUS_INVALID_MESSAGE;
            nested.payload_length-=3;
        }
        h=&nested;
    }
    if (db && (h->message_type==MCM_MSG_POST_PHOTOS || h->message_type==MCM_MSG_POST_ITEM || h->message_type==MCM_MSG_RELIST)) {
        status=campus_publish_guard(db,user);
        if (status) return status;
    }
    if (!s->runtime || read_only(h->message_type)) {
        status=market_dispatch(s,user,h,payload,response,capacity,size);
        if (!status) *event=e;
        return status;
    }
    candidate=malloc(sizeof *candidate);
    if (!candidate) return MCM_STATUS_INTERNAL_ERROR;
    *candidate=*s;
    size_t reply_capacity=capacity<sizeof reply ? capacity : sizeof reply;
    if (db && (h->message_type==MCM_MSG_ITEM_UNLIST || h->message_type==MCM_MSG_RELIST))
        status=campus_stock(candidate,user,h,payload,reply,reply_capacity,&n);
    else status=market_dispatch(candidate,user,h,payload,reply,reply_capacity,&n);
    if (status) { free(candidate); return status; }
    if (candidate->last_event_id!=s->last_event_id) {
        mcm_item item={0};
        mcm_trade trade={0};
        if (h->message_type==MCM_MSG_POST_ITEM || h->message_type==MCM_MSG_POST_PHOTOS) {
            (void)mcm_decode_ext_item(reply+MCM_HEADER_SIZE,MCM_ITEM_WIRE_SIZE,&item);
            /* The course UDP frame can announce only a concrete fixed price. */
            if (item.price_cents && !item.expected_max_cents) e.type=MCM_EVENT_NEW_ITEM;
            e.price_cents=item.price_cents;
        } else if (!db) {
            /* Course trade events expose the buyer ID and negotiated price. */
            if(h->message_type==MCM_MSG_AGREE_OFFER || h->message_type==MCM_MSG_AGREE_PRICE) trade=candidate->trades[candidate->trade_count-1];
            else (void)mcm_decode_trade(reply+MCM_HEADER_SIZE,MCM_TRADE_WIRE_SIZE,&trade);
            for (size_t i=0;i<candidate->item_count;++i)
                if (candidate->items[i].item_id==trade.item_id) { item=candidate->items[i]; break; }
            e.type=(h->message_type==MCM_MSG_ACCEPT_OFFER || h->message_type==MCM_MSG_AGREE_OFFER || h->message_type==MCM_MSG_AGREE_PRICE)?MCM_EVENT_RESERVED:MCM_EVENT_COMPLETED;
            e.trade_id=trade.trade_id; e.buyer_id=trade.buyer_id; e.price_cents=trade.price_cents;
        }
        e.event_id=candidate->last_event_id; e.item_id=item.item_id; e.seller_id=item.seller_id;
        memcpy(e.title,item.title,sizeof e.title);
        if (e.type && mcm_udp_encode(&e,check,sizeof check)!=MCM_UDP_OK) { free(candidate); return MCM_STATUS_INTERNAL_ERROR; }
    }
    /* Candidate starts as an exact copy: unchanged retries need no disk write.
     * No pointers into the candidate escape; all allocation/encoding precedes rename. */
    if (changed(s,candidate) && (db ? campus_save(s,candidate,publication,publication_size,reply+MCM_HEADER_SIZE) :
                             snapshot_save(s->runtime->snapshot_path,candidate))<0) {
        int saved=errno;
        fprintf(stderr,"ERROR snapshot save path=%s request=%u type=%u: %s\n",
                s->runtime->snapshot_path,h->request_id,h->message_type,strerror(saved));
        free(candidate); *save_failed=1; return MCM_STATUS_INTERNAL_ERROR;
    }
    *s=*candidate;
    free(candidate);
    if (publication) reply[5]=MCM_MSG_PUBLISH;
    memcpy(response,reply,n); *size=n; *event=e;
    return 0;
}

void market_notify(const market_store *s, const mcm_udp_event *e) {
    uint8_t wire[MCM_UDP_EVENT_SIZE];
    ssize_t count;
    char host[INET_ADDRSTRLEN];
    const market_runtime *r=s->runtime;
    if (!r || r->udp_fd<0 || !e->type) return;
    if (mcm_udp_encode(e,wire,sizeof wire)!=MCM_UDP_OK) return; /* Prevalidated before save. */
#ifdef MCM_TEST_PERSISTENCE
    if (getenv("MCM_TEST_UDP_FAIL")) { count=-1; errno=EIO; }
    else
#endif
    count=sendto(r->udp_fd,wire,sizeof wire,0,(const struct sockaddr *)&r->udp_target,sizeof r->udp_target);
    if (count!=(ssize_t)sizeof wire) {
        int saved=count<0?errno:EIO;
        if (!inet_ntop(AF_INET,&r->udp_target.sin_addr,host,sizeof host)) strcpy(host,"?");
        fprintf(stderr,"ERROR UDP send event=%u type=%s target=%s:%u: %s\n",e->event_id,
                mcm_udp_type_name(e->type),host,ntohs(r->udp_target.sin_port),strerror(saved));
    }
}
