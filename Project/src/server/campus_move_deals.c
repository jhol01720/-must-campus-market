#include "campus_move_deals.h"
#include "campus_move.h"
#include "campus_contacts.h"
#include <stdlib.h>
#include <string.h>

typedef struct { uint32_t batch, deadline; } move_round;
typedef struct { uint32_t start, end; } interval;
typedef struct {
    size_t slot;
    uint32_t item;
    uint8_t item_state;
    move_round round;
    interval selection;
} negotiation;

static uint32_t read32(const uint8_t *p) {
    return (uint32_t)p[0]<<24 | (uint32_t)p[1]<<16 | (uint32_t)p[2]<<8 | p[3];
}

static void put32(uint8_t *p,uint32_t n) {
    p[0]=(uint8_t)(n>>24); p[1]=(uint8_t)(n>>16); p[2]=(uint8_t)(n>>8); p[3]=(uint8_t)n;
}

int campus_move_deals_schema(sqlite3 *db) {
    const char *sql=
        "CREATE TABLE IF NOT EXISTS move_selection("
        "offer INTEGER NOT NULL REFERENCES conversation(id),batch INTEGER NOT NULL REFERENCES move_batch(id),"
        "start INTEGER NOT NULL,end INTEGER NOT NULL CHECK(start<end),PRIMARY KEY(offer,batch));"
        "CREATE TABLE IF NOT EXISTS move_order("
        "trade_id INTEGER PRIMARY KEY REFERENCES order_terms(id),offer INTEGER NOT NULL UNIQUE REFERENCES conversation(id),"
        "batch INTEGER NOT NULL REFERENCES move_batch(id));"
        "CREATE TABLE IF NOT EXISTS move_order_window("
        "trade_id INTEGER NOT NULL REFERENCES move_order(trade_id),start INTEGER NOT NULL,end INTEGER NOT NULL,"
        "CHECK(start<end),PRIMARY KEY(trade_id,start));";
    return sqlite3_exec(db,sql,NULL,NULL,NULL)==SQLITE_OK ? 0 : -1;
}

static sqlite3_stmt *prepare(sqlite3 *db,const char *sql) {
    sqlite3_stmt *q=NULL;
    if (sqlite3_prepare_v2(db,sql,-1,&q,NULL)!=SQLITE_OK) return NULL;
    return q;
}

static uint16_t finish(sqlite3_stmt *q) {
    int rc=sqlite3_step(q);
    sqlite3_finalize(q);
    return rc==SQLITE_DONE ? 0 : MCM_STATUS_INTERNAL_ERROR;
}

static uint16_t current_round(sqlite3 *db,uint32_t item,move_round *round) {
    sqlite3_stmt *q=prepare(db,"SELECT b.id,b.deadline FROM move_current c JOIN move_batch b ON b.id=c.batch WHERE c.item=?");
    if (!q) return MCM_STATUS_INTERNAL_ERROR;
    sqlite3_bind_int64(q,1,item);
    int rc=sqlite3_step(q);
    if (rc==SQLITE_ROW) {
        round->batch=(uint32_t)sqlite3_column_int64(q,0);
        round->deadline=(uint32_t)sqlite3_column_int64(q,1);
    }
    sqlite3_finalize(q);
    return rc==SQLITE_DONE || rc==SQLITE_ROW ? 0 : MCM_STATUS_INTERNAL_ERROR;
}

uint16_t campus_move_check_open(sqlite3 *db,uint32_t item) {
    move_round r={0};
    uint16_t status=current_round(db,item,&r);
    if (status) return status;
    return r.batch && move_now()>=r.deadline ? MCM_STATUS_INVALID_STATE : 0;
}

static size_t offer_slot(const market_store *s,uint32_t id) {
    size_t i=0;
    while (i<s->offer_count && s->offers[i].offer_id!=id) ++i;
    return i;
}

static const mcm_item *item_by_id(const market_store *s,uint32_t item) {
    for (size_t i=0;i<s->item_count;i++)
        if (s->items[i].item_id==item) return &s->items[i];
    return NULL;
}

static const mcm_trade *trade_by_id(const market_store *s,uint32_t id) {
    for (size_t i=0;i<s->trade_count;i++)
        if (s->trades[i].trade_id==id) return &s->trades[i];
    return NULL;
}

static int open_offer(const mcm_offer *o) {
    return o->state==MCM_OFFER_PENDING || o->state==MCM_OFFER_INQUIRY;
}

/* Legacy agreement payloads carry neither the pickup round nor an operation nonce.
 * Only the versioned move command can consent to and reserve a moving item. */
uint16_t campus_move_guard(const market_store *s,uint32_t user,const mcm_header *h,const uint8_t *p) {
    if (!user || h->payload_length<4) return 0;
    sqlite3 *db=s->runtime->db;
    uint32_t id=read32(p);
    switch (h->message_type) {
    case MCM_MSG_INQUIRE: {
        for (size_t i=0;i<s->offer_count;i++) {
            const mcm_offer *o=&s->offers[i];
            if (o->item_id==id && o->buyer_id==user && open_offer(o)) return 0;
        }
        const mcm_item *item=item_by_id(s,id);
        if (item) {
            uint16_t contact=campus_contact_new_thread(db,user,item->seller_id);
            if (contact) return contact;
        }
        return campus_move_check_open(db,id);
    }
    case MCM_MSG_WEB_OFFER:
    case MCM_MSG_MAKE_OFFER:
        return campus_move_check_open(db,id);
    case MCM_MSG_RELIST: {
        const mcm_trade *t=trade_by_id(s,id);
        return t && t->seller_id==user ? campus_move_check_open(db,t->item_id) : 0;
    }
    case MCM_MSG_SET_PRICE:
    case MCM_MSG_AGREE_LISTED:
    case MCM_MSG_AGREE_OFFER:
    case MCM_MSG_AGREE_PRICE:
    case MCM_MSG_ACCEPT_OFFER: {
        size_t i=offer_slot(s,id);
        if (i==s->offer_count) return 0;
        const mcm_offer *o=&s->offers[i];
        const mcm_item *item=item_by_id(s,o->item_id);
        if (!item || (user!=o->buyer_id && user!=item->seller_id)) return 0;
        if (h->message_type==MCM_MSG_SET_PRICE) return campus_move_check_open(db,o->item_id);
        move_round r={0};
        uint16_t status=current_round(db,o->item_id,&r);
        if (status) return status;
        return r.batch ? MCM_STATUS_INVALID_STATE : 0;
    }
    default: return 0;
    }
}

static uint16_t invalidate_terms(market_store *s,size_t slot) {
    if (s->enhanced.price_versions[slot]==UINT32_MAX) return MCM_STATUS_RESOURCE_LIMIT;
    ++s->enhanced.price_versions[slot];
    s->enhanced.agreements[slot]=MCM_DEAL_MANAGED;
    s->enhanced.has_negotiation=s->enhanced.has_deals=1;
    ++s->enhanced.revision;
    return 0;
}

uint16_t campus_move_reset_terms(market_store *s,uint32_t item) {
    for (size_t i=0;i<s->offer_count;++i) {
        if (s->offers[i].item_id==item && open_offer(&s->offers[i])) {
            uint16_t status=invalidate_terms(s,i);
            if (status) return status;
        }
    }
    return 0;
}

static uint16_t load_terms(const market_store *s,uint32_t user,uint32_t offer,negotiation *n) {
    n->slot=offer_slot(s,offer);
    if (n->slot==s->offer_count) return MCM_STATUS_NOT_FOUND;
    const mcm_offer *o=&s->offers[n->slot];
    const mcm_item *item=item_by_id(s,o->item_id);
    if (!item) return MCM_STATUS_INTERNAL_ERROR;
    if (user!=o->buyer_id && user!=item->seller_id) return MCM_STATUS_NOT_FOUND;
    n->item=item->item_id;
    n->item_state=item->state;
    sqlite3 *db=s->runtime->db;
    /* A cancelled order can predate a later round for this same item. Its
     * original parties keep seeing the selection that produced that order. */
    sqlite3_stmt *q=prepare(db,"SELECT b.id,b.deadline,p.start,p.end FROM move_current c "
        "LEFT JOIN move_order o ON o.offer=?2 JOIN move_batch b ON b.id=coalesce(o.batch,c.batch) "
        "LEFT JOIN move_selection p ON p.offer=?2 AND p.batch=b.id WHERE c.item=?1");
    if (!q) return MCM_STATUS_INTERNAL_ERROR;
    sqlite3_bind_int64(q,1,n->item); sqlite3_bind_int64(q,2,offer);
    int rc=sqlite3_step(q);
    if (rc==SQLITE_ROW) {
        n->round.batch=(uint32_t)sqlite3_column_int64(q,0);
        n->round.deadline=(uint32_t)sqlite3_column_int64(q,1);
        n->selection.start=(uint32_t)sqlite3_column_int64(q,2);
        n->selection.end=(uint32_t)sqlite3_column_int64(q,3);
    }
    sqlite3_finalize(q);
    if (rc==SQLITE_DONE) return MCM_STATUS_NOT_FOUND;
    return rc==SQLITE_ROW ? 0 : MCM_STATUS_INTERNAL_ERROR;
}

static uint16_t overlaps(sqlite3 *db,const negotiation *n,uint32_t now,interval windows[MOVE_LIMIT],size_t *count) {
    /* Eligibility compares exact seconds. A meeting records a minute, so keep the
     * reservation minute in each surviving interval when both parties offered it. */
    const char *sql="SELECT max(start,?2,?6),min(end,?3,?5) FROM move_window "
                    "WHERE batch=?1 AND max(start,?2,?4)<min(end,?3,?5) ORDER BY start";
    sqlite3_stmt *q=prepare(db,sql);
    if (!q) return MCM_STATUS_INTERNAL_ERROR;
    sqlite3_bind_int64(q,1,n->round.batch); sqlite3_bind_int64(q,2,n->selection.start);
    sqlite3_bind_int64(q,3,n->selection.end); sqlite3_bind_int64(q,4,now);
    sqlite3_bind_int64(q,5,n->round.deadline); sqlite3_bind_int64(q,6,now-now%60);
    *count=0;
    int rc;
    while ((rc=sqlite3_step(q))==SQLITE_ROW) {
        uint32_t start=(uint32_t)sqlite3_column_int64(q,0);
        uint32_t end=(uint32_t)sqlite3_column_int64(q,1);
        if (*count && start<=windows[*count-1].end) {
            if (end>windows[*count-1].end) windows[*count-1].end=end;
        } else {
            if (*count==MOVE_LIMIT) break;
            windows[(*count)++]=(interval){start,end};
        }
    }
    sqlite3_finalize(q);
    if (rc!=SQLITE_DONE) return MCM_STATUS_INTERNAL_ERROR;
    return *count ? 0 : MCM_STATUS_INVALID_STATE;
}

static uint16_t set_pickup(market_store *s,uint32_t user,const uint8_t *p,negotiation *n,uint32_t now) {
    if (user!=s->offers[n->slot].buyer_id) return MCM_STATUS_FORBIDDEN;
    interval selected={read32(p+28),read32(p+32)};
    if (!selected.start || selected.start>=selected.end) return MCM_STATUS_INVALID_MESSAGE;
    int changed=n->selection.start!=selected.start || n->selection.end!=selected.end;
    n->selection=selected;
    interval windows[MOVE_LIMIT];
    size_t count;
    sqlite3 *db=s->runtime->db;
    uint16_t status=overlaps(db,n,now,windows,&count);
    if (status || !changed) return status;
    status=invalidate_terms(s,n->slot);
    if (status) return status;
    sqlite3_stmt *q=prepare(db,"INSERT INTO move_selection(offer,batch,start,end) VALUES(?,?,?,?) "
                                "ON CONFLICT(offer,batch) DO UPDATE SET start=excluded.start,end=excluded.end");
    if (!q) return MCM_STATUS_INTERNAL_ERROR;
    sqlite3_bind_int64(q,1,s->offers[n->slot].offer_id); sqlite3_bind_int64(q,2,n->round.batch);
    sqlite3_bind_int64(q,3,selected.start); sqlite3_bind_int64(q,4,selected.end);
    return finish(q);
}

static uint16_t store_windows(sqlite3 *db,const negotiation *n,const mcm_offer *o,const interval *windows,size_t count) {
    sqlite3_stmt *q=prepare(db,"INSERT INTO move_order(trade_id,offer,batch) VALUES(?,?,?)");
    if (!q) return MCM_STATUS_INTERNAL_ERROR;
    sqlite3_bind_int64(q,1,o->trade_id); sqlite3_bind_int64(q,2,o->offer_id); sqlite3_bind_int64(q,3,n->round.batch);
    uint16_t status=finish(q);
    if (status) return status;
    for (size_t i=0;i<count;i++) {
        q=prepare(db,"INSERT INTO move_order_window(trade_id,start,end) VALUES(?,?,?)");
        if (!q) return MCM_STATUS_INTERNAL_ERROR;
        sqlite3_bind_int64(q,1,o->trade_id); sqlite3_bind_int64(q,2,windows[i].start);
        sqlite3_bind_int64(q,3,windows[i].end);
        status=finish(q);
        if (status) return status;
    }
    return 0;
}

static uint16_t apply_agreement(market_store *s,uint32_t user,const mcm_header *h,const uint8_t *p,
                                const negotiation *n,uint32_t now,interval *windows,size_t *count) {
    if (p[28]>1) return MCM_STATUS_INVALID_MESSAGE;
    mcm_header command=*h;
    command.message_type=p[28] ? MCM_MSG_AGREE_LISTED : MCM_MSG_AGREE_PRICE;
    command.payload_length=8;
    uint8_t payload[8],reply[MCM_MAX_FRAME_SIZE];
    put32(payload,s->offers[n->slot].offer_id); put32(payload+4,s->enhanced.price_versions[n->slot]);
    size_t length;
    uint16_t status=market_dispatch(s,user,&command,payload,reply,sizeof reply,&length);
    if (status || !s->offers[n->slot].trade_id) return status;
    /* market_dispatch has only touched the isolated candidate. Without a still-open
     * intersection this final consent, the order and the invalidations all roll back. */
    return overlaps(s->runtime->db,n,now,windows,count);
}

static uint16_t stage_action(const market_store *before,market_store *s,uint32_t user,const mcm_header *h,
                             const uint8_t *p,uint8_t *body,size_t *len) {
    uint32_t offer=read32(p+16);
    negotiation n={0};
    uint16_t status=load_terms(s,user,offer,&n);
    if (status) return status;
    if (read32(p+20)!=n.round.batch || read32(p+24)!=s->enhanced.price_versions[n.slot])
        return MCM_STATUS_CONFLICT;
    const mcm_offer *o=&s->offers[n.slot];
    sqlite3 *db=s->runtime->db;
    if (o->trade_id && h->message_type==MCM_MSG_MOVE_AGREE) {
        /* A fresh operation on an already agreed version only records its receipt. */
        const mcm_trade *trade=trade_by_id(s,o->trade_id);
        if (!trade) return MCM_STATUS_INTERNAL_ERROR;
        if (trade->state==MCM_TRADE_CANCELLED || p[28]) return MCM_STATUS_INVALID_STATE;
    } else {
        if (!open_offer(o) || n.item_state!=MCM_ITEM_AVAILABLE)
            return MCM_STATUS_ITEM_NOT_AVAILABLE;
        uint32_t now=move_now();
        if (now>=n.round.deadline) return MCM_STATUS_INVALID_STATE;
        interval windows[MOVE_LIMIT];
        size_t count=0;
        if (h->message_type==MCM_MSG_MOVE_PICKUP) status=set_pickup(s,user,p,&n,now);
        else status=apply_agreement(s,user,h,p,&n,now,windows,&count);
        if (status) return status;
        if (s->enhanced.revision!=before->enhanced.revision && campus_stage_core(before,s,0)<0)
            return MCM_STATUS_INTERNAL_ERROR;
        if (o->trade_id) {
            status=store_windows(db,&n,o,windows,count);
            if (status) return status;
        }
    }
    *len=move_receipt_body(body,h->message_type,n.round.batch,offer,o->trade_id,&n.item,1);
    return move_save_receipt(db,user,h->message_type,p,h->payload_length,body,*len)<0 ? MCM_STATUS_INTERNAL_ERROR : 0;
}

static uint16_t order_windows(const market_store *s,uint32_t user,uint32_t id,uint8_t *out,size_t *len) {
    const mcm_trade *trade=trade_by_id(s,id);
    if (!trade || (trade->buyer_id!=user && trade->seller_id!=user)) return MCM_STATUS_NOT_FOUND;
    sqlite3_stmt *q=prepare(s->runtime->db,"SELECT o.batch,w.start,w.end FROM move_order o "
        "JOIN move_order_window w ON w.trade_id=o.trade_id WHERE o.trade_id=? ORDER BY w.start");
    if (!q) return MCM_STATUS_INTERNAL_ERROR;
    sqlite3_bind_int64(q,1,id);
    memset(out,0,5);
    *len=5;
    int rc;
    while ((rc=sqlite3_step(q))==SQLITE_ROW && out[4]<MOVE_LIMIT) {
        put32(out,(uint32_t)sqlite3_column_int64(q,0));
        put32(out+*len,(uint32_t)sqlite3_column_int64(q,1)); put32(out+*len+4,(uint32_t)sqlite3_column_int64(q,2));
        ++out[4]; *len+=8;
    }
    sqlite3_finalize(q);
    return rc==SQLITE_DONE ? 0 : MCM_STATUS_INTERNAL_ERROR;
}

uint16_t campus_move_deals(market_store *s,uint32_t user,const mcm_header *h,const uint8_t *p,uint8_t *out,size_t *len) {
    uint8_t opcode=h->message_type;
    if (!user) return MCM_STATUS_UNAUTHORIZED;
    if (opcode==MCM_MSG_MOVE_ORDER || opcode==MCM_MSG_MOVE_PRIVATE) {
        if (h->payload_length!=4 || !read32(p)) return MCM_STATUS_INVALID_MESSAGE;
        if (opcode==MCM_MSG_MOVE_ORDER) return order_windows(s,user,read32(p),out,len);
        negotiation n={0};
        uint16_t status=load_terms(s,user,read32(p),&n);
        if (status) return status;
        put32(out,n.round.batch); put32(out+4,n.selection.start); put32(out+8,n.selection.end);
        put32(out+12,s->enhanced.price_versions[n.slot]); *len=16;
        return 0;
    }
    if ((opcode!=MCM_MSG_MOVE_AGREE && opcode!=MCM_MSG_MOVE_PICKUP) ||
        h->payload_length!=(opcode==MCM_MSG_MOVE_AGREE ? 29u : 36u) || !memcmp(p,(uint8_t[16]){0},16))
        return MCM_STATUS_INVALID_MESSAGE;
    sqlite3 *db=s->runtime->db;
    if (sqlite3_exec(db,"BEGIN IMMEDIATE",NULL,NULL,NULL)!=SQLITE_OK) return MCM_STATUS_INTERNAL_ERROR;
    uint16_t status=move_replay(db,user,opcode,p,h->payload_length,out,len);
    market_store *next=NULL;
    if (status==MCM_STATUS_NOT_FOUND) {
        next=malloc(sizeof *next);
        if (!next) status=MCM_STATUS_INTERNAL_ERROR;
        else {
            *next=*s;
            status=stage_action(s,next,user,h,p,out,len);
        }
    }
    if (!status && sqlite3_exec(db,"COMMIT",NULL,NULL,NULL)!=SQLITE_OK) status=MCM_STATUS_INTERNAL_ERROR;
    if (status) sqlite3_exec(db,"ROLLBACK",NULL,NULL,NULL);
    else if (next) *s=*next;
    free(next);
    return status;
}

uint16_t campus_move_meeting_time(sqlite3 *db,uint32_t trade,const uint8_t *local_time) {
    const char *sql="SELECT NOT EXISTS(SELECT 1 FROM move_order WHERE trade_id=?1) OR "
        "EXISTS(SELECT 1 FROM move_order_window WHERE trade_id=?1 "
        "AND start<=unixepoch(?2,'-8 hours') AND unixepoch(?2,'-8 hours')<end)";
    sqlite3_stmt *q=prepare(db,sql);
    if (!q) return MCM_STATUS_INTERNAL_ERROR;
    sqlite3_bind_int64(q,1,trade); sqlite3_bind_text(q,2,(const char *)local_time,16,SQLITE_STATIC);
    int rc=sqlite3_step(q);
    uint16_t status=rc!=SQLITE_ROW ? MCM_STATUS_INTERNAL_ERROR :
        sqlite3_column_int(q,0) ? 0 : MCM_STATUS_INVALID_STATE;
    sqlite3_finalize(q);
    return status;
}
