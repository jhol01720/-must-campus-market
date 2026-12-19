#include "campus_incidents.h"
#include "campus_media_checks.h"
#include "campus_db.h"
#include "campus_move_deals.h"
#include "enhanced.h"
#include <stdlib.h>
#include <string.h>

enum { POST_SIZE=149, RESPONSE_SIZE=80, PAGE_LIMIT=20, RECEIPT_SIZE=16 };
enum { OPEN, FOUND, WITHDRAWN, EXPIRED };
_Static_assert(4+PAGE_LIMIT*POST_SIZE <= MCM_MAX_PAYLOAD_SIZE, "wanted page capacity");

int campus_wanted_schema(sqlite3 *db) {
    const char *sql=
        "CREATE TABLE IF NOT EXISTS wanted_post("
        "id INTEGER PRIMARY KEY CHECK(id BETWEEN 1 AND 4294967295),owner INTEGER NOT NULL,"
        "rule INTEGER NOT NULL,title TEXT NOT NULL,condition TEXT,area INTEGER NOT NULL,"
        "deadline TEXT,budget INTEGER,status INTEGER NOT NULL DEFAULT 0 CHECK(status BETWEEN 0 AND 2));"
        "CREATE INDEX IF NOT EXISTS wanted_by_owner ON wanted_post(owner,id);"
        "CREATE VIEW IF NOT EXISTS wanted_card AS SELECT id,owner,title,condition,area,deadline,budget,"
        "CASE WHEN status=0 AND deadline<date('now','+8 hours') THEN 3 ELSE status END AS state FROM wanted_post;"
        "CREATE TABLE IF NOT EXISTS wanted_response("
        "id INTEGER PRIMARY KEY CHECK(id BETWEEN 1 AND 4294967295),post INTEGER NOT NULL REFERENCES wanted_post(id),"
        "seller INTEGER NOT NULL,item INTEGER NOT NULL REFERENCES catalog(id),offer INTEGER REFERENCES conversation(id),"
        "UNIQUE(post,item));"
        "CREATE INDEX IF NOT EXISTS wanted_by_post ON wanted_response(post,id);"
        "CREATE INDEX IF NOT EXISTS wanted_by_seller ON wanted_response(post,seller,id);"
        "CREATE TABLE IF NOT EXISTS wanted_note(id INTEGER PRIMARY KEY,post INTEGER NOT NULL REFERENCES wanted_post(id),sender INTEGER NOT NULL,item INTEGER REFERENCES catalog(id),body TEXT NOT NULL);"
        "CREATE INDEX IF NOT EXISTS wanted_note_post ON wanted_note(post,id);"
        "CREATE TABLE IF NOT EXISTS wanted_receipt(owner INTEGER NOT NULL,nonce BLOB NOT NULL,"
        "kind INTEGER NOT NULL,payload BLOB NOT NULL,result BLOB NOT NULL,PRIMARY KEY(owner,nonce));";
    return sqlite3_exec(db,sql,NULL,NULL,NULL)==SQLITE_OK ? 0 : -1;
}

static uint32_t read32(const uint8_t *p) {
    return (uint32_t)p[0]<<24 | (uint32_t)p[1]<<16 | (uint32_t)p[2]<<8 | p[3];
}

static void put32(uint8_t *p, uint32_t value) {
    p[0]=(uint8_t)(value>>24); p[1]=(uint8_t)(value>>16);
    p[2]=(uint8_t)(value>>8); p[3]=(uint8_t)value;
}

static sqlite3_stmt *prepare(sqlite3 *db, const char *sql) {
    sqlite3_stmt *q=NULL;
    if (sqlite3_prepare_v2(db,sql,-1,&q,NULL)!=SQLITE_OK) return NULL;
    return q;
}

static uint16_t finish(sqlite3_stmt *q) {
    int rc=sqlite3_step(q);
    sqlite3_finalize(q);
    return rc==SQLITE_DONE ? 0 : MCM_STATUS_INTERNAL_ERROR;
}

static int empty_bytes(const uint8_t *p, size_t n) {
    for (size_t i=0;i<n;i++) if (p[i]) return 0;
    return 1;
}

static int valid_date(const uint8_t *p) {
    if (empty_bytes(p,10)) return 1;
    for (size_t i=0;i<10;i++) {
        if (i==4 || i==7) { if (p[i]!='-') return 0; }
        else if (p[i]<'0' || p[i]>'9') return 0;
    }
    unsigned year=(p[0]-'0')*1000+(p[1]-'0')*100+(p[2]-'0')*10+p[3]-'0';
    unsigned month=(p[5]-'0')*10+p[6]-'0', day=(p[8]-'0')*10+p[9]-'0';
    const unsigned days[]={0,31,28,31,30,31,30,31,31,30,31,30,31};
    if (!year || !month || month>12 || !day) return 0;
    int leap=year%4==0 && (year%100!=0 || year%400==0);
    return day<=days[month]+(month==2 && leap);
}

/* The same view supplies the state to readers and writers, including at midnight in Macau. */
static uint16_t post_state(sqlite3 *db,uint32_t post,uint32_t *owner,int *state) {
    sqlite3_stmt *q=prepare(db,"SELECT owner,state FROM wanted_card WHERE id=?");
    if (!q) return MCM_STATUS_INTERNAL_ERROR;
    sqlite3_bind_int64(q,1,post);
    int rc=sqlite3_step(q);
    if (rc==SQLITE_ROW) {
        *owner=(uint32_t)sqlite3_column_int64(q,0);
        *state=sqlite3_column_int(q,1);
    }
    sqlite3_finalize(q);
    if (rc==SQLITE_ROW) return 0;
    return rc==SQLITE_DONE ? MCM_STATUS_NOT_FOUND : MCM_STATUS_INTERNAL_ERROR;
}

static uint16_t replay(sqlite3 *db,uint32_t user,const mcm_header *h,const uint8_t *p,uint8_t *out) {
    sqlite3_stmt *q=prepare(db,"SELECT kind,payload,result FROM wanted_receipt WHERE owner=? AND nonce=?");
    if (!q) return MCM_STATUS_INTERNAL_ERROR;
    sqlite3_bind_int64(q,1,user);
    sqlite3_bind_blob(q,2,p,16,SQLITE_STATIC);
    int rc=sqlite3_step(q);
    uint16_t status=MCM_STATUS_INTERNAL_ERROR;
    if (rc==SQLITE_DONE) status=MCM_STATUS_NOT_FOUND;
    if (rc==SQLITE_ROW && sqlite3_column_bytes(q,2)==RECEIPT_SIZE) {
        if (h->message_type!=MCM_MSG_WANTED_RECEIPT &&
            (sqlite3_column_int(q,0)!=h->message_type ||
             sqlite3_column_bytes(q,1)!=(int)h->payload_length-16 ||
             memcmp(sqlite3_column_blob(q,1),p+16,h->payload_length-16))) status=MCM_STATUS_CONFLICT;
        else { memcpy(out,sqlite3_column_blob(q,2),RECEIPT_SIZE); status=0; }
    }
    sqlite3_finalize(q);
    return status;
}

static uint16_t save_receipt(sqlite3 *db,uint32_t user,const mcm_header *h,const uint8_t *p,const uint8_t *out) {
    sqlite3_stmt *q=prepare(db,"INSERT INTO wanted_receipt VALUES(?,?,?,?,?)");
    if (!q) return MCM_STATUS_INTERNAL_ERROR;
    sqlite3_bind_int64(q,1,user);
    sqlite3_bind_blob(q,2,p,16,SQLITE_STATIC);
    sqlite3_bind_int(q,3,h->message_type);
    sqlite3_bind_blob(q,4,p+16,(int)h->payload_length-16,SQLITE_STATIC);
    sqlite3_bind_blob(q,5,out,RECEIPT_SIZE,SQLITE_STATIC);
    return finish(q);
}

static uint16_t publish(market_store *s,uint32_t user,const uint8_t *p,uint8_t *out) {
    uint32_t rule=read32(p), budget=read32(p+143);
    if (!rule || !mcm_nonblank_single_line(p+4,64) ||
        (!empty_bytes(p+68,64) && !mcm_nonblank_single_line(p+68,64)) ||
        p[132]>3 || !valid_date(p+133) || budget>MCM_PRICE_MAX_CENTS) return MCM_STATUS_INVALID_MESSAGE;
    size_t i=0;
    while (i<s->enhanced.wish_count && s->enhanced.wishes[i].rule_id!=rule) i++;
    if (i==s->enhanced.wish_count) return MCM_STATUS_NOT_FOUND;
    if (s->enhanced.wishes[i].user_id!=user) return MCM_STATUS_FORBIDDEN;
    sqlite3 *db=s->runtime->db;
    sqlite3_stmt *q=prepare(db,"INSERT INTO wanted_post(owner,rule,title,condition,area,deadline,budget)"
                               " SELECT ?1,?2,?3,?4,?5,?6,?7 WHERE ?6 IS NULL OR ?6>=date('now','+8 hours')");
    if (!q) return MCM_STATUS_INTERNAL_ERROR;
    sqlite3_bind_int64(q,1,user); sqlite3_bind_int64(q,2,rule);
    sqlite3_bind_text(q,3,(const char *)p+4,-1,SQLITE_STATIC);
    if (p[68]) sqlite3_bind_text(q,4,(const char *)p+68,-1,SQLITE_STATIC);
    sqlite3_bind_int(q,5,p[132]);
    if (p[133]) sqlite3_bind_text(q,6,(const char *)p+133,10,SQLITE_STATIC);
    if (budget) sqlite3_bind_int64(q,7,budget);
    uint16_t status=finish(q);
    if (status) return status;
    if (!sqlite3_changes(db)) return MCM_STATUS_INVALID_MESSAGE;
    put32(out,(uint32_t)sqlite3_last_insert_rowid(db));
    return 0;
}

/* Reuse normal publication and inquiry validation on an isolated candidate. Its catalog
 * or conversation must exist inside this transaction before a response can reference it. */
static uint16_t stage_command(market_store *s,market_store **candidate,uint32_t user,uint8_t kind,
                              const uint8_t *payload,uint32_t length,unsigned city,uint32_t *id) {
    uint8_t reply[MCM_MAX_FRAME_SIZE];
    size_t size;
    mcm_header h={MCM_PROTOCOL_MAGIC,MCM_PROTOCOL_VERSION,kind,MCM_FLAGS_REQUEST,1,length};
    *candidate=malloc(sizeof **candidate);
    if (!*candidate) return MCM_STATUS_INTERNAL_ERROR;
    **candidate=*s;
    uint16_t status=campus_move_guard(s,user,&h,payload);
    if (!status) status=market_dispatch(*candidate,user,&h,payload,reply,sizeof reply,&size);
    if (status) return status;
    *id=read32(reply+MCM_HEADER_SIZE);
    if ((*candidate)->item_count==s->item_count && (*candidate)->offer_count==s->offer_count) {
        free(*candidate);
        *candidate=NULL;
    } else if (campus_stage_core(s,*candidate,city)<0) return MCM_STATUS_INTERNAL_ERROR;
    return 0;
}

static uint16_t respond(market_store *s,market_store **candidate,uint32_t user,const uint8_t *p,
                        uint32_t length,uint8_t *out) {
    sqlite3 *db=s->runtime->db;
    uint32_t post=read32(p), item=read32(p+4), owner;
    int state;
    if (!post || (item ? length!=8 : (length!=433 && length!=437 && length!=436 && length!=440))) return MCM_STATUS_INVALID_MESSAGE;
    uint16_t status=post_state(db,post,&owner,&state);
    if (status) return status;
    if (user==owner) return MCM_STATUS_FORBIDDEN;
    if (state!=OPEN) return MCM_STATUS_INVALID_STATE;
    if (!item) {
        if (!p[8] || p[8]>MCM_LOCATION_MACAU_OFFCAMPUS || !p[9+324] ||
            !mcm_nonblank_single_line(p+9+64,256)) return MCM_STATUS_INVALID_MESSAGE;
        uint32_t len=length-9;
        if(campus_declared(len) && !campus_declarations_valid(p+9,len)) return MCM_STATUS_INVALID_MESSAGE;
        status=stage_command(s,candidate,user,MCM_MSG_POST_PHOTOS,p+9,len-(campus_declared(len)?3:0),p[8],&item);
        if(!status && campus_bind_declarations(db,p+9,len)<0) return MCM_STATUS_INTERNAL_ERROR;
        if (status) return status;
    } else {
        size_t i=0;
        while (i<s->item_count && s->items[i].item_id!=item) i++;
        if (i==s->item_count) return MCM_STATUS_NOT_FOUND;
        if (s->items[i].seller_id!=user) return MCM_STATUS_FORBIDDEN;
        if (s->items[i].state!=MCM_ITEM_AVAILABLE) return MCM_STATUS_ITEM_NOT_AVAILABLE;
        status=campus_move_check_open(db,item);
        if (status) return status;
    }
    sqlite3_stmt *q=prepare(db,"INSERT INTO wanted_response(post,seller,item) VALUES(?,?,?)"
                               " ON CONFLICT(post,item) DO NOTHING");
    if (!q) return MCM_STATUS_INTERNAL_ERROR;
    sqlite3_bind_int64(q,1,post); sqlite3_bind_int64(q,2,user); sqlite3_bind_int64(q,3,item);
    status=finish(q);
    if (status) return status;
    if (!sqlite3_changes(db)) return MCM_STATUS_CONFLICT;
    put32(out,post); put32(out+4,(uint32_t)sqlite3_last_insert_rowid(db)); put32(out+8,item);
    return 0;
}

/* An order reached through the product page has the same two parties even if
 * neither selected the wanted response before the post closed. */
static uint32_t order_thread(const market_store *s,uint32_t buyer,uint32_t item) {
    for (size_t i=s->trade_count;i>0;i--) {
        const mcm_trade *trade=&s->trades[i-1];
        if (trade->item_id==item && trade->buyer_id==buyer &&
            (trade->state==MCM_TRADE_RESERVED || trade->state==MCM_TRADE_COMPLETED))
            return trade->offer_id;
    }
    return 0;
}

static uint16_t chat(market_store *s,market_store **candidate,uint32_t user,const uint8_t *p,uint8_t *out) {
    sqlite3 *db=s->runtime->db;
    uint32_t post=read32(p), response=read32(p+4), owner;
    int state;
    if (!post || !response) return MCM_STATUS_INVALID_MESSAGE;
    uint16_t status=post_state(db,post,&owner,&state);
    if (status) return status;
    if (user!=owner) return MCM_STATUS_FORBIDDEN;
    sqlite3_stmt *q=prepare(db,"SELECT item,offer FROM wanted_response WHERE post=? AND id=?");
    if (!q) return MCM_STATUS_INTERNAL_ERROR;
    sqlite3_bind_int64(q,1,post); sqlite3_bind_int64(q,2,response);
    int rc=sqlite3_step(q);
    uint32_t item=(uint32_t)sqlite3_column_int64(q,0), offer=(uint32_t)sqlite3_column_int64(q,1);
    sqlite3_finalize(q);
    if (rc!=SQLITE_ROW) return rc==SQLITE_DONE ? MCM_STATUS_NOT_FOUND : MCM_STATUS_INTERNAL_ERROR;
    put32(out,post); put32(out+4,response); put32(out+8,item);
    if (!offer) {
        offer=order_thread(s,user,item);
        if (!offer) {
            if (state!=OPEN) return MCM_STATUS_INVALID_STATE;
            status=stage_command(s,candidate,user,MCM_MSG_INQUIRE,out+8,4,0,&offer);
            if (status) return status;
        }
        q=prepare(db,"UPDATE wanted_response SET offer=? WHERE id=?");
        if (!q) return MCM_STATUS_INTERNAL_ERROR;
        sqlite3_bind_int64(q,1,offer); sqlite3_bind_int64(q,2,response);
        status=finish(q);
        if (status) return status;
    }
    put32(out+12,offer);
    return 0;
}

static uint16_t close_post(sqlite3 *db,uint32_t user,const uint8_t *p,uint8_t *out) {
    uint32_t post=read32(p), owner;
    int state;
    if (!post || (p[4]!=FOUND && p[4]!=WITHDRAWN)) return MCM_STATUS_INVALID_MESSAGE;
    uint16_t status=post_state(db,post,&owner,&state);
    if (status) return status;
    if (owner!=user) return MCM_STATUS_FORBIDDEN;
    if (state!=OPEN) return MCM_STATUS_INVALID_STATE;
    sqlite3_stmt *q=prepare(db,"UPDATE wanted_post SET status=? WHERE id=?");
    if (!q) return MCM_STATUS_INTERNAL_ERROR;
    sqlite3_bind_int(q,1,p[4]); sqlite3_bind_int64(q,2,post);
    put32(out,post);
    return finish(q);
}

static int copy_text(sqlite3_stmt *q,int column,uint8_t *out,size_t max) {
    int bytes=sqlite3_column_bytes(q,column);
    if (bytes<0 || (size_t)bytes>max) return -1;
    if (bytes) {
        const void *text=sqlite3_column_text(q,column);
        if (!text) return -1;
        memcpy(out,text,(size_t)bytes);
    }
    return 0;
}

static int encode_post(sqlite3_stmt *q,uint32_t user,uint8_t *out) {
    put32(out,(uint32_t)sqlite3_column_int64(q,0));
    out[4]=(uint8_t)sqlite3_column_int(q,1);
    out[5]=(uint32_t)sqlite3_column_int64(q,2)==user;
    out[134]=(uint8_t)sqlite3_column_int(q,5);
    put32(out+145,(uint32_t)sqlite3_column_int64(q,7));
    return copy_text(q,3,out+6,63) || copy_text(q,4,out+70,63) || copy_text(q,6,out+135,10);
}

static int encode_response(const market_store *s,sqlite3_stmt *q,uint32_t buyer,uint8_t *out) {
    for (int col=0;col<3;col++) put32(out+4*col,(uint32_t)sqlite3_column_int64(q,col));
    uint32_t offer=(uint32_t)sqlite3_column_int64(q,3);
    if (!offer) offer=order_thread(s,buyer,(uint32_t)sqlite3_column_int64(q,2));
    put32(out+12,offer);
    return copy_text(q,4,out+16,63);
}

static uint16_t page(sqlite3_stmt *q,uint32_t user,const market_store *response_store,uint8_t *out,size_t *n) {
    /* The outer frame supplies a zeroed payload, including padding and the final cursor. */
    size_t width=response_store ? RESPONSE_SIZE : POST_SIZE;
    *n=4;
    int rc;
    while ((rc=sqlite3_step(q))==SQLITE_ROW) {
        if (*n==4+PAGE_LIMIT*width) { memcpy(out,out+*n-width,4); break; }
        if (response_store ? encode_response(response_store,q,user,out+*n) : encode_post(q,user,out+*n)) {
            sqlite3_finalize(q);
            return MCM_STATUS_INTERNAL_ERROR;
        }
        *n+=width;
    }
    sqlite3_finalize(q);
    return rc==SQLITE_DONE || rc==SQLITE_ROW ? 0 : MCM_STATUS_INTERNAL_ERROR;
}

static uint16_t posts(sqlite3 *db,uint32_t user,const uint8_t *p,int detail,uint8_t *out,size_t *n) {
    uint32_t id=read32(p);
    if (detail ? !id : ((p[4]>2 && p[4]!=4 && p[4]!=5) || p[5]>1)) return MCM_STATUS_INVALID_MESSAGE;
    sqlite3_stmt *q=prepare(db,detail ?
        "SELECT id,state,owner,title,condition,area,deadline,budget FROM wanted_card WHERE id=?1 "
        "AND (state!=2 OR owner=?2 OR EXISTS(SELECT 1 FROM wanted_response WHERE post=?1 AND seller=?2))" :
        "SELECT id,state,owner,title,condition,area,deadline,budget FROM wanted_card "
        "WHERE id<?1 AND ((?2 AND owner=?3) OR (NOT ?2 AND state=0)) AND (?4=0 OR area IN(?4,3) OR (?4=1 AND area IN(4,5))) ORDER BY id DESC");
    if (!q) return MCM_STATUS_INTERNAL_ERROR;
    sqlite3_bind_int64(q,1,id ? id : INT64_MAX);
    if (!detail) {
        sqlite3_bind_int(q,2,p[5]); sqlite3_bind_int64(q,3,user); sqlite3_bind_int(q,4,p[4]);
        return page(q,user,NULL,out,n);
    }
    sqlite3_bind_int64(q,2,user);
    int rc=sqlite3_step(q);
    uint16_t status=MCM_STATUS_INTERNAL_ERROR;
    if (rc==SQLITE_DONE) status=MCM_STATUS_NOT_FOUND;
    if (rc==SQLITE_ROW && !encode_post(q,user,out)) { *n=POST_SIZE; status=0; }
    sqlite3_finalize(q);
    return status;
}

static uint16_t responses(const market_store *s,uint32_t user,const uint8_t *p,uint8_t *out,size_t *n) {
    sqlite3 *db=s->runtime->db;
    uint32_t post=read32(p), before=read32(p+4), owner;
    int state;
    if (!post) return MCM_STATUS_INVALID_MESSAGE;
    uint16_t status=post_state(db,post,&owner,&state);
    if (status) return status;
    sqlite3_stmt *q=prepare(db,"SELECT r.id,r.seller,r.item,r.offer,c.title FROM wanted_response r JOIN catalog c"
                               " ON c.id=r.item WHERE r.post=? AND r.id<? AND (? OR r.seller=?) ORDER BY r.id DESC");
    if (!q) return MCM_STATUS_INTERNAL_ERROR;
    sqlite3_bind_int64(q,1,post); sqlite3_bind_int64(q,2,before ? before : INT64_MAX);
    sqlite3_bind_int(q,3,owner==user); sqlite3_bind_int64(q,4,user);
    return page(q,owner,s,out,n);
}

static uint16_t add_note(market_store *s,uint32_t user,const uint8_t *p,uint8_t *out) {
    uint32_t post=read32(p),item=read32(p+4),owner=0;
    int state=0;
    uint16_t status=post_state(s->runtime->db,post,&owner,&state);
    if(status) return status;
    if(user==owner || state!=OPEN) return MCM_STATUS_INVALID_STATE;
    if(!deal_text_valid(p+8)) return MCM_STATUS_INVALID_MESSAGE;
    if(item){
        size_t i=0;
        while(i<s->item_count && s->items[i].item_id!=item) i++;
        if(i==s->item_count || s->items[i].seller_id!=user || s->items[i].state!=1) return MCM_STATUS_INVALID_STATE;
    }
    sqlite3_stmt *q=prepare(s->runtime->db,"INSERT INTO wanted_note(post,sender,item,body) VALUES(?,?,?,?)");
    if(!q) return MCM_STATUS_INTERNAL_ERROR;
    sqlite3_bind_int64(q,1,post);sqlite3_bind_int64(q,2,user);
    if(item) sqlite3_bind_int64(q,3,item);
    sqlite3_bind_text(q,4,(const char*)p+8,-1,SQLITE_STATIC);
    status=finish(q);
    if(!status){put32(out,post);put32(out+4,(uint32_t)sqlite3_last_insert_rowid(s->runtime->db));put32(out+8,item);}
    return status;
}

static uint16_t notes(sqlite3 *db,uint32_t user,const uint8_t *p,uint8_t *out,size_t *n) {
    uint32_t post=read32(p),after=read32(p+4),owner=0;int state=0;
    uint16_t status=post_state(db,post,&owner,&state);
    if(status) return status;
    sqlite3_stmt *q=prepare(db,"SELECT id,sender,item,body FROM wanted_note WHERE post=?1 AND id>?2 AND (?3=?4 OR sender=?3) ORDER BY id LIMIT 11");
    if(!q) return MCM_STATUS_INTERNAL_ERROR;
    sqlite3_bind_int64(q,1,post);sqlite3_bind_int64(q,2,after);
    sqlite3_bind_int64(q,3,user);sqlite3_bind_int64(q,4,owner);
    *n=4;
    int rc;
    uint32_t last=0;
    while((rc=sqlite3_step(q))==SQLITE_ROW){
        if(*n==4+10*268){put32(out,last);break;}
        last=(uint32_t)sqlite3_column_int64(q,0);put32(out+*n,last);
        put32(out+*n+4,(uint32_t)sqlite3_column_int64(q,1));put32(out+*n+8,(uint32_t)sqlite3_column_int64(q,2));
        if(copy_text(q,3,out+*n+12,255)){status=MCM_STATUS_INTERNAL_ERROR;break;}
        *n+=268;
    }
    sqlite3_finalize(q);
    return rc==SQLITE_DONE || rc==SQLITE_ROW ? status : MCM_STATUS_INTERNAL_ERROR;
}

uint16_t campus_wanted(market_store *s,uint32_t user,const mcm_header *h,const uint8_t *p,uint8_t *out,size_t *n) {
    sqlite3 *db=s->runtime->db;
    uint32_t length=h->payload_length;
    switch (h->message_type) {
    case MCM_MSG_WANTED_LIST:
        if (length!=6) return MCM_STATUS_INVALID_MESSAGE;
        return posts(db,user,p,0,out,n);
    case MCM_MSG_WANTED_DETAIL:
        if (length!=4) return MCM_STATUS_INVALID_MESSAGE;
        return posts(db,user,p,1,out,n);
    case MCM_MSG_WANTED_NOTES:
        if(length!=8) return MCM_STATUS_INVALID_MESSAGE;
        return notes(db,user,p,out,n);
    case MCM_MSG_WANTED_NOTE:
        if(length!=280) return MCM_STATUS_INVALID_MESSAGE;
        break;
    case MCM_MSG_WANTED_RESPONSES:
        if (length!=8) return MCM_STATUS_INVALID_MESSAGE;
        return responses(s,user,p,out,n);
    case MCM_MSG_WANTED_RECEIPT:
        if (length!=16 || empty_bytes(p,16)) return MCM_STATUS_INVALID_MESSAGE;
        *n=RECEIPT_SIZE;
        return replay(db,user,h,p,out);
    case MCM_MSG_WANTED_PUBLISH:
        if (length!=163) return MCM_STATUS_INVALID_MESSAGE;
        break;
    case MCM_MSG_WANTED_RESPOND:
        if (length!=24 && length!=449 && length!=453 && length!=452 && length!=456) return MCM_STATUS_INVALID_MESSAGE;
        break;
    case MCM_MSG_WANTED_CHAT:
        if (length!=24) return MCM_STATUS_INVALID_MESSAGE;
        break;
    case MCM_MSG_WANTED_CLOSE:
        if (length!=21) return MCM_STATUS_INVALID_MESSAGE;
        break;
    default: return MCM_STATUS_INVALID_MESSAGE;
    }
    if (empty_bytes(p,16)) return MCM_STATUS_INVALID_MESSAGE;
    if (sqlite3_exec(db,"BEGIN IMMEDIATE",NULL,NULL,NULL)!=SQLITE_OK) return MCM_STATUS_INTERNAL_ERROR;
    market_store *candidate=NULL;
    uint16_t status=replay(db,user,h,p,out);
    if (status==MCM_STATUS_NOT_FOUND && h->message_type==MCM_MSG_WANTED_RESPOND && length>24) {
        uint16_t restricted=campus_publish_guard(db,user);
        if (restricted) status=restricted;
    }
    if (status==MCM_STATUS_NOT_FOUND) {
        switch (h->message_type) {
        case MCM_MSG_WANTED_PUBLISH: status=publish(s,user,p+16,out); break;
        case MCM_MSG_WANTED_NOTE: status=add_note(s,user,p+16,out);break;
        case MCM_MSG_WANTED_RESPOND: status=respond(s,&candidate,user,p+16,length-16,out); break;
        case MCM_MSG_WANTED_CHAT: status=chat(s,&candidate,user,p+16,out); break;
        case MCM_MSG_WANTED_CLOSE: status=close_post(db,user,p+16,out); break;
        }
        if (!status) status=save_receipt(db,user,h,p,out);
    }
    if (!status && sqlite3_exec(db,"COMMIT",NULL,NULL,NULL)!=SQLITE_OK) status=MCM_STATUS_INTERNAL_ERROR;
    if (status) sqlite3_exec(db,"ROLLBACK",NULL,NULL,NULL);
    else {
        if (candidate) { *s=*candidate; campus_refresh_badges(s); }
        *n=RECEIPT_SIZE;
    }
    free(candidate);
    return status;
}
