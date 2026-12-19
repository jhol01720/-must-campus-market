#include "enhanced.h"
#include "market_runtime.h"
#include <string.h>

static uint32_t read32(const uint8_t *p) {
    return ((uint32_t)p[0]<<24) | ((uint32_t)p[1]<<16) | ((uint32_t)p[2]<<8) | p[3];
}
static void write32(uint8_t *p, uint32_t num) {
    p[0]=(uint8_t)(num>>24); p[1]=(uint8_t)(num>>16); p[2]=(uint8_t)(num>>8); p[3]=(uint8_t)num;
}

int deal_text_valid(const uint8_t *text) {
    /* Reuse the item description codec's canonical UTF-8 and padding checks. */
    uint8_t post[MCM_POST_ITEM_REQUEST_SIZE]={0};
    mcm_post_item_request decoded;
    post[0]='x';
    memcpy(post+64,text,256);
    write32(post+320,1);
    return mcm_decode_post_item_request(post,sizeof post,&decoded)==MCM_CODEC_OK &&
           decoded.description[strspn(decoded.description," ")]!='\0';
}

static uint16_t reply(const mcm_header *h, uint8_t *out, size_t cap, size_t *size, size_t length) {
    mcm_header res=*h;
    res.flags=MCM_FLAGS_SUCCESS;
    res.payload_length=(uint32_t)length;
    if (mcm_encode_header(&res,out,cap)!=MCM_CODEC_OK) return MCM_STATUS_INTERNAL_ERROR;
    *size=MCM_HEADER_SIZE+length;
    return 0;
}

static uint16_t original(market_store *s, uint32_t user, const mcm_header *h, uint8_t type,
                         const uint8_t *p, uint8_t *out, size_t cap, size_t *size) {
    mcm_header nested=*h;
    nested.message_type=type;
    uint16_t status=market_dispatch(s,user,&nested,p,out,cap,size);
    if (!status) out[5]=h->message_type;
    return status;
}

static uint16_t offer_reply(const mcm_offer *offer, const mcm_header *h,
                            uint8_t *out, size_t cap, size_t *size) {
    if (mcm_encode_ext_offer(offer,out+MCM_HEADER_SIZE,MCM_OFFER_WIRE_SIZE)!=MCM_CODEC_OK)
        return MCM_STATUS_INTERNAL_ERROR;
    return reply(h,out,cap,size,MCM_OFFER_WIRE_SIZE);
}

static uint16_t inquire(market_store *s, uint32_t user, uint32_t item_id, const mcm_header *h,
                        uint8_t *out, size_t cap, size_t *size) {
    const mcm_item *item=NULL;
    for (size_t i=0;i<s->item_count;i++)
        if (s->items[i].item_id==item_id) { item=&s->items[i]; break; }
    if (!item) return MCM_STATUS_NOT_FOUND;
    if (item->seller_id==user) return MCM_STATUS_FORBIDDEN;
    if (item->state!=MCM_ITEM_AVAILABLE) return MCM_STATUS_ITEM_NOT_AVAILABLE;
    for (size_t i=0;i<s->offer_count;i++) {
        const mcm_offer *o=&s->offers[i];
        if (o->item_id==item_id && o->buyer_id==user &&
            (o->state==MCM_OFFER_INQUIRY || o->state==MCM_OFFER_PENDING))
            return offer_reply(o,h,out,cap,size);
    }
    if (s->offer_count==MCM_MAX_OFFERS || s->last_offer_id==UINT32_MAX)
        return MCM_STATUS_RESOURCE_LIMIT;
    size_t i=s->offer_count++;
    s->offers[i]=(mcm_offer){.offer_id=++s->last_offer_id,.item_id=item_id,
                             .buyer_id=user,.state=MCM_OFFER_INQUIRY};
    s->enhanced.agreements[i]=MCM_DEAL_MANAGED;
    s->enhanced.has_deals=s->enhanced.has_negotiation=1;
    s->enhanced.revision++;
    return offer_reply(&s->offers[i],h,out,cap,size);
}

static uint16_t change_handoff(market_store *s, uint32_t user, mcm_trade *trade, mcm_item *item,
                               const mcm_header *h, uint8_t *out, size_t cap, size_t *size) {
    if (h->message_type==MCM_MSG_CANCEL_HANDOFF) {
        if (trade->state==MCM_TRADE_RESERVED && item->state==MCM_ITEM_RESERVED) {
            trade->state=MCM_TRADE_CANCELLED;
            trade->seller_confirmed=trade->buyer_confirmed=0;
            item->state=MCM_ITEM_OFF_SHELF;
            s->enhanced.has_deals=s->enhanced.has_negotiation=1;
            s->enhanced.revision++;
        } else if (trade->state!=MCM_TRADE_CANCELLED) return MCM_STATUS_INVALID_STATE;
        if (mcm_encode_ext_trade(trade,out+MCM_HEADER_SIZE,MCM_TRADE_WIRE_SIZE)!=MCM_CODEC_OK)
            return MCM_STATUS_INTERNAL_ERROR;
        return reply(h,out,cap,size,MCM_TRADE_WIRE_SIZE);
    }
    if (user!=item->seller_id) return MCM_STATUS_FORBIDDEN;
    if (trade->state!=MCM_TRADE_CANCELLED) return MCM_STATUS_INVALID_STATE;
    /* A delayed relist for an older trade cannot reopen a later handoff. */
    for (size_t i=(size_t)(trade-s->trades)+1;i<s->trade_count;i++)
        if (s->trades[i].item_id==item->item_id) return MCM_STATUS_INVALID_STATE;
    if (item->state==MCM_ITEM_OFF_SHELF) {
        item->state=MCM_ITEM_AVAILABLE;
        s->enhanced.revision++;
    } else if (item->state!=MCM_ITEM_AVAILABLE) return MCM_STATUS_INVALID_STATE;
    if (mcm_encode_ext_item(item,out+MCM_HEADER_SIZE,MCM_ITEM_WIRE_SIZE)!=MCM_CODEC_OK)
        return MCM_STATUS_INTERNAL_ERROR;
    return reply(h,out,cap,size,MCM_ITEM_WIRE_SIZE);
}

uint16_t deal_dispatch(market_store *s, uint32_t user, const mcm_header *h,
                       const uint8_t *p, uint8_t *out, size_t cap, size_t *size) {
    mcm_enhanced *e=&s->enhanced;
    uint8_t *body=out+MCM_HEADER_SIZE;
    uint8_t type=h->message_type;
    size_t expected=4;
    if (type==MCM_MSG_WEB_OFFER || type==MCM_MSG_THREAD || type==MCM_MSG_THREAD_TERMS ||
        type==MCM_MSG_AGREE_PRICE || type==MCM_MSG_AGREE_LISTED) expected=8;
    if (type==MCM_MSG_SET_PRICE) expected=12;
    if (type==MCM_MSG_SEND_TEXT) expected=4+16+256;
    if (h->payload_length!=expected || !read32(p)) return MCM_STATUS_INVALID_MESSAGE;
    if (!user) return MCM_STATUS_UNAUTHORIZED;
    if (type==MCM_MSG_INQUIRE) return inquire(s,user,read32(p),h,out,cap,size);
    if (type==MCM_MSG_WEB_OFFER) {
        uint16_t status=original(s,user,h,MCM_MSG_MAKE_OFFER,p,out,cap,size);
        if (status) return status;
        e->agreements[s->offer_count-1]=MCM_DEAL_MANAGED;
        e->has_deals=1;
        e->revision++;
        return 0;
    }
    uint32_t id=read32(p);
    mcm_trade *trade=NULL;
    if (type==MCM_MSG_BUYER_FINISH || type==MCM_MSG_CANCEL_HANDOFF || type==MCM_MSG_RELIST) {
        for (size_t i=0;i<s->trade_count;i++)
            if (s->trades[i].trade_id==id) { trade=&s->trades[i]; break; }
        if (!trade) return MCM_STATUS_NOT_FOUND;
        if (type==MCM_MSG_BUYER_FINISH && trade->buyer_id!=user) return MCM_STATUS_FORBIDDEN;
        id=trade->offer_id;
    }
    size_t index=0;
    while (index<s->offer_count && s->offers[index].offer_id!=id) index++;
    if (index==s->offer_count) return MCM_STATUS_NOT_FOUND;
    mcm_offer *offer=&s->offers[index];
    mcm_item *item=NULL;
    for (size_t i=0;i<s->item_count;i++)
        if (s->items[i].item_id==offer->item_id) { item=&s->items[i]; break; }
    if (!item) return MCM_STATUS_INTERNAL_ERROR;
    if (item->seller_id!=user && offer->buyer_id!=user) return MCM_STATUS_FORBIDDEN;
    uint8_t *flags=&e->agreements[index];
    uint32_t *version=&e->price_versions[index];
    if (type==MCM_MSG_CANCEL_HANDOFF || type==MCM_MSG_RELIST)
        return change_handoff(s,user,trade,item,h,out,cap,size);
    if (!trade && offer->trade_id) {
        for (size_t i=0;i<s->trade_count;i++)
            if (s->trades[i].trade_id==offer->trade_id) { trade=&s->trades[i]; break; }
        if (!trade) return MCM_STATUS_INTERNAL_ERROR;
    }
    if (type==MCM_MSG_SET_PRICE || type==MCM_MSG_AGREE_LISTED) {
        int listed=type==MCM_MSG_AGREE_LISTED;
        if (listed && (item->expected_max_cents || !item->price_cents ||
                       offer->state!=MCM_OFFER_INQUIRY)) return MCM_STATUS_INVALID_STATE;
        uint32_t price=listed ? item->price_cents : read32(p+8);
        if (!price || price>MCM_PRICE_MAX_CENTS) return MCM_STATUS_INVALID_MESSAGE;
        if (item->state!=MCM_ITEM_AVAILABLE ||
            (offer->state!=MCM_OFFER_INQUIRY && offer->state!=MCM_OFFER_PENDING))
            return MCM_STATUS_INVALID_STATE;
        if (read32(p+4)!=*version) return MCM_STATUS_CONFLICT;
        if (price!=offer->price_cents) {
            if (*version==UINT32_MAX) return MCM_STATUS_RESOURCE_LIMIT;
            offer->price_cents=price;
            offer->state=MCM_OFFER_PENDING;
            *flags=MCM_DEAL_MANAGED;
            if (listed) *flags |= user==item->seller_id ? MCM_SELLER_AGREES : MCM_BUYER_AGREES;
            (*version)++;
            e->has_deals=e->has_negotiation=1;
            e->revision++;
        }
        return offer_reply(offer,h,out,cap,size);
    }
    if (type==MCM_MSG_BUYER_FINISH) {
        /* The course shortcut requires enhanced price consents. Campus also handles
         * reservations imported from the original offer/accept protocol. */
        if (!(s->runtime && s->runtime->db) && *flags!=MCM_BOTH_AGREE && trade->state!=MCM_TRADE_COMPLETED)
            return MCM_STATUS_INVALID_STATE;
        return original(s,user,h,MCM_MSG_CONFIRM_TRADE,p,out,cap,size);
    }
    if (type==MCM_MSG_THREAD || type==MCM_MSG_THREAD_TERMS) {
        /* Offer and item state distinguish this price's deal from competing offers. */
        write32(body,offer->offer_id); write32(body+4,item->seller_id); write32(body+8,offer->buyer_id);
        write32(body+12,offer->trade_id); write32(body+16,offer->price_cents);
        body[20]=*flags; body[21]=offer->state; body[22]=item->state; body[23]=0;
        size_t length=24;
        if (type==MCM_MSG_THREAD_TERMS) {
            write32(body+24,*version);
            write32(body+28,trade ? trade->state : 0);
            length=32;
        }
        uint32_t after=read32(p+4);
        for (size_t i=after;i<e->message_count;i++) {
            const mcm_message *m=&e->messages[i];
            if (m->offer_id!=id) continue;
            if (length+264>MCM_MAX_PAYLOAD_SIZE) { body[23]=1; break; }
            write32(body+length,(uint32_t)i+1); write32(body+length+4,m->sender_id);
            memcpy(body+length+8,m->text,256); length+=264;
        }
        return reply(h,out,cap,size,length);
    }
    if (type==MCM_MSG_SEND_TEXT) {
        const uint8_t zeros[16]={0};
        if (!memcmp(p+4,zeros,16) || !deal_text_valid(p+20)) return MCM_STATUS_INVALID_MESSAGE;
        for (size_t i=0;i<e->message_count;i++) {
            const mcm_message *m=&e->messages[i];
            if (m->offer_id==id && m->sender_id==user && !memcmp(m->nonce,p+4,16)) {
                if (memcmp(m->text,p+20,256)) return MCM_STATUS_CONFLICT;
                write32(body,(uint32_t)i+1);
                return reply(h,out,cap,size,4);
            }
        }
        if (offer->state!=MCM_OFFER_PENDING && offer->state!=MCM_OFFER_INQUIRY &&
            !(trade && trade->state==MCM_TRADE_RESERVED)) return MCM_STATUS_INVALID_STATE;
        if (e->message_count==MCM_MAX_MESSAGES) return MCM_STATUS_RESOURCE_LIMIT;
        mcm_message *m=&e->messages[e->message_count++];
        m->offer_id=id; m->sender_id=user;
        memcpy(m->nonce,p+4,16); memcpy(m->text,p+20,256);
        e->has_deals=1; e->revision++;
        write32(body,(uint32_t)e->message_count);
        return reply(h,out,cap,size,4);
    }
    if (type!=MCM_MSG_AGREE_OFFER && type!=MCM_MSG_AGREE_PRICE) return MCM_STATUS_INVALID_MESSAGE;
    if ((type==MCM_MSG_AGREE_PRICE ? read32(p+4) : 0)!=*version) return MCM_STATUS_CONFLICT;
    if (trade && trade->state==MCM_TRADE_CANCELLED) return MCM_STATUS_INVALID_STATE;
    /* Acceptance fixes this offer's price, including legacy offers with no consent bits. */
    if (offer->state==MCM_OFFER_ACCEPTED) return offer_reply(offer,h,out,cap,size);
    if (offer->state!=MCM_OFFER_PENDING) return MCM_STATUS_ITEM_NOT_AVAILABLE;
    uint8_t before=*flags;
    *flags |= MCM_DEAL_MANAGED | (user==item->seller_id ? MCM_SELLER_AGREES : MCM_BUYER_AGREES);
    if (*flags==MCM_BOTH_AGREE) {
        /* Both principals have independently consented to this exact offer. */
        mcm_header accept=*h;
        accept.payload_length=4;
        uint16_t status=original(s,item->seller_id,&accept,MCM_MSG_ACCEPT_OFFER,p,out,cap,size);
        if (status) { *flags=before; return status; }
    }
    if (*flags!=before) { e->has_deals=1; e->revision++; }
    return offer_reply(offer,h,out,cap,size);
}
