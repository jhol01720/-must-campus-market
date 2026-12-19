#ifdef __APPLE__
#define _DARWIN_C_SOURCE
#endif
#define _XOPEN_SOURCE 700
#include "campus_incidents.h"
#include "campus_media_checks.h"
#include "campus_db.h"
#include "campus_media.h"
#include "campus_contacts.h"
#include "campus_move.h"
#include "campus_move_deals.h"
#include "snapshot.h"
#include "enhanced.h"
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#ifdef __APPLE__
#include <CommonCrypto/CommonDigest.h>
#else
#include <openssl/sha.h>
#endif

static uint32_t read32(const uint8_t *p) {
    return (uint32_t)p[0]<<24 | (uint32_t)p[1]<<16 | (uint32_t)p[2]<<8 | p[3];
}
static void put32(uint8_t *p, uint32_t value) {
    p[0]=(uint8_t)(value>>24); p[1]=(uint8_t)(value>>16); p[2]=(uint8_t)(value>>8); p[3]=(uint8_t)value;
}
static sqlite3_stmt *prepare(sqlite3 *db, const char *sql) {
    sqlite3_stmt *q=NULL;
    if (sqlite3_prepare_v2(db,sql,-1,&q,NULL)!=SQLITE_OK) return NULL;
    return q;
}
static int finish(sqlite3_stmt *q) {
    int rc=sqlite3_step(q);
    sqlite3_finalize(q);
    return rc==SQLITE_DONE ? 0 : -1;
}
static int run(sqlite3 *db, const char *sql) {
    return sqlite3_exec(db,sql,NULL,NULL,NULL)==SQLITE_OK ? 0 : -1;
}
static int save_core(sqlite3 *db, const market_store *s) {
    uint8_t *wire=NULL;
    size_t size;
    if (snapshot_encode(s,&wire,&size)<0) return -1;
    sqlite3_stmt *q=prepare(db,"INSERT OR REPLACE INTO core VALUES(1,?)");
    sqlite3_bind_blob(q,1,wire,(int)size,SQLITE_STATIC);
    int rc=finish(q);
    free(wire);
    return rc;
}
static int save_item(sqlite3 *db, const market_store *s, const mcm_item *item, unsigned city) {
    uint8_t wire[MCM_ENHANCED_ITEM_SIZE]={0};
    if (mcm_encode_ext_item(item,wire,336)!=MCM_CODEC_OK) return -1;
    for (size_t i=0;i<s->enhanced.image_count;i++) {
        const mcm_image_ref *ref=&s->enhanced.images[i];
        if (ref->item_id!=item->item_id) continue;
        if (ref->position>=3 || wire[336]>=3) return -1;
        memcpy(wire+337+33*ref->position,ref->ref,33);
        wire[336]++;
    }
    sqlite3_stmt *q=prepare(db,"INSERT INTO catalog VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET state=excluded.state,body=excluded.body,title=excluded.title,description=excluded.description,price=excluded.price");
    sqlite3_bind_int64(q,1,item->item_id);
    sqlite3_bind_int64(q,2,item->seller_id);
    sqlite3_bind_int(q,3,item->state);
    sqlite3_bind_int(q,4,(int)city);
    sqlite3_bind_blob(q,5,wire,sizeof wire,SQLITE_STATIC);
    sqlite3_bind_text(q,6,item->title,-1,SQLITE_STATIC);
    sqlite3_bind_text(q,7,item->description,-1,SQLITE_STATIC);
    if (item->price_cents) sqlite3_bind_int64(q,8,item->price_cents);
    else sqlite3_bind_null(q,8);
    return finish(q);
}
/* The catalog uses state 4 for both cancellation and manual withdrawal. Only
 * a cancelled handoff may restore stock. This distinction survives restarts. */
static uint16_t manual_unlist_status(sqlite3 *db, uint32_t id, int *withdrawn) {
    sqlite3_stmt *q=prepare(db,"SELECT 1 FROM manual_unlist WHERE item=?");
    if (!q) return MCM_STATUS_INTERNAL_ERROR;
    sqlite3_bind_int64(q,1,id);
    int rc=sqlite3_step(q);
    sqlite3_finalize(q);
    *withdrawn=rc==SQLITE_ROW;
    return (rc==SQLITE_ROW || rc==SQLITE_DONE) ? 0 : MCM_STATUS_INTERNAL_ERROR;
}

/* market_execute supplies an isolated candidate and persists it before replying. */
uint16_t campus_stock(market_store *s,uint32_t user,const mcm_header *h,const uint8_t *p,
                      uint8_t *out,size_t cap,size_t *size) {
    sqlite3 *db=s->runtime->db;
    int withdrawn=0;
    if (h->message_type==MCM_MSG_RELIST) {
        uint16_t status=market_dispatch(s,user,h,p,out,cap,size);
        if (status) return status;
        uint32_t item_id=read32(out+MCM_HEADER_SIZE);
        sqlite3_stmt *q=prepare(db,"SELECT 1 FROM incident_hold WHERE item=?");
        if (!q) return MCM_STATUS_INTERNAL_ERROR;
        sqlite3_bind_int64(q,1,item_id);
        int held=sqlite3_step(q);
        sqlite3_finalize(q);
        if (held==SQLITE_ROW) return MCM_STATUS_FORBIDDEN;
        if (held!=SQLITE_DONE) return MCM_STATUS_INTERNAL_ERROR;
        status=manual_unlist_status(db,item_id,&withdrawn);
        if (status) return status;
        return withdrawn ? MCM_STATUS_INVALID_STATE : 0;
    }
    if (h->payload_length!=4 || !read32(p)) return MCM_STATUS_INVALID_MESSAGE;
    if (!user) return MCM_STATUS_UNAUTHORIZED;
    uint32_t id=read32(p);
    size_t i=0;
    while (i<s->item_count && s->items[i].item_id!=id) ++i;
    if (i==s->item_count) return MCM_STATUS_NOT_FOUND;
    mcm_item *item=&s->items[i];
    if (item->seller_id!=user) return MCM_STATUS_FORBIDDEN;
    if (item->state==MCM_ITEM_OFF_SHELF) {
        uint16_t status=manual_unlist_status(db,id,&withdrawn);
        if (status) return status;
        if (!withdrawn) {
            sqlite3_stmt *q=prepare(db,"INSERT OR IGNORE INTO manual_unlist SELECT item FROM incident_hold WHERE item=?");
            if (!q) return MCM_STATUS_INTERNAL_ERROR;
            sqlite3_bind_int64(q,1,id);
            if (finish(q)<0) return MCM_STATUS_INTERNAL_ERROR;
            if (!sqlite3_changes(db)) return MCM_STATUS_INVALID_STATE;
        }
    } else if (item->state!=MCM_ITEM_AVAILABLE) return MCM_STATUS_INVALID_STATE;

    mcm_header reply=*h;
    reply.flags=MCM_FLAGS_SUCCESS;
    reply.payload_length=5;
    if (cap<MCM_HEADER_SIZE+5 || mcm_encode_header(&reply,out,cap)!=MCM_CODEC_OK)
        return MCM_STATUS_INTERNAL_ERROR;
    if (item->state==MCM_ITEM_AVAILABLE) {
        item->state=MCM_ITEM_OFF_SHELF;
        s->enhanced.has_deals=s->enhanced.has_negotiation=1;
        market_invalidate_offers(s,id);
    }
    put32(out+MCM_HEADER_SIZE,id);
    out[MCM_HEADER_SIZE+4]=item->state;
    *size=MCM_HEADER_SIZE+5;
    return 0;
}

static int sync_business(sqlite3 *db, const market_store *old, const market_store *s, unsigned city) {
    for (size_t i=0;i<s->item_count;i++) {
        if (old && i<old->item_count && old->items[i].state==s->items[i].state) continue;
        if (save_item(db,s,&s->items[i],city)<0) return -1;
        if (old && i<old->item_count && old->items[i].state==MCM_ITEM_AVAILABLE &&
            s->items[i].state==MCM_ITEM_OFF_SHELF) {
            sqlite3_stmt *q=prepare(db,"INSERT INTO manual_unlist(item) VALUES(?)");
            if (!q) return -1;
            sqlite3_bind_int64(q,1,s->items[i].item_id);
            if (finish(q)<0) return -1;
        }
    }
    for (size_t i=old?old->offer_count:0;i<s->offer_count;i++) {
        const mcm_offer *o=&s->offers[i];
        sqlite3_stmt *q=prepare(db,"INSERT INTO conversation(id,item,seller,buyer) SELECT ?,id,seller,? FROM catalog WHERE id=?");
        sqlite3_bind_int64(q,1,o->offer_id);
        sqlite3_bind_int64(q,2,o->buyer_id);
        sqlite3_bind_int64(q,3,o->item_id);
        if (finish(q)<0 || sqlite3_changes(db)!=1) return -1;
    }
    for(size_t i=0;i<s->offer_count;i++){
        const mcm_offer *offer=&s->offers[i];
        unsigned prior=old && i<old->offer_count ? old->enhanced.agreements[i] : 0;
        uint32_t version=s->enhanced.price_versions[i];
        if(old && i<old->offer_count && old->enhanced.price_versions[i]!=version) prior=0;
        unsigned flags=s->enhanced.agreements[i];
        if(offer->trade_id || flags==prior || !offer->price_cents) continue;
        for(unsigned kind=MCM_SELLER_AGREES;kind<=MCM_BUYER_AGREES;kind*=2){
            if(!(flags & kind) || (prior & kind)) continue;
            sqlite3_stmt *q=prepare(db,"INSERT OR IGNORE INTO exchange_notice(recipient,thread,kind,version,price) "
                "SELECT CASE WHEN ?1=1 THEN buyer ELSE seller END,id,?1,?2,?3 FROM conversation WHERE id=?4");
            if(!q) return -1;
            sqlite3_bind_int(q,1,(int)kind);sqlite3_bind_int64(q,2,version);
            sqlite3_bind_int64(q,3,offer->price_cents);sqlite3_bind_int64(q,4,offer->offer_id);
            if(finish(q)<0)return -1;
        }
    }
    /* Revoke agreement in the very same transaction that cancels the reservation. */
    for (size_t i=0;old && i<old->trade_count;i++) {
        const mcm_trade *t=&s->trades[i];
        if (t->state==MCM_TRADE_COMPLETED && old->trades[i].state!=MCM_TRADE_COMPLETED &&
            (campus_stage_wish_prompts(db,s,t)<0 || campus_handoff_time(db,t->trade_id)<0)) return -1;
        if (t->state!=MCM_TRADE_CANCELLED || old->trades[i].state==MCM_TRADE_CANCELLED) continue;
        sqlite3_stmt *q=prepare(db,"UPDATE meeting SET buyer_confirmed=0,seller_confirmed=0 WHERE trade=?");
        sqlite3_bind_int64(q,1,t->trade_id);
        if (finish(q)<0) return -1;
    }
    for (size_t i=old?old->trade_count:0;i<s->trade_count;i++) {
        const mcm_trade *t=&s->trades[i];
        sqlite3_stmt *q=prepare(db,"INSERT INTO order_terms SELECT ?,?,?,city,body FROM catalog WHERE id=?");
        sqlite3_bind_int64(q,1,t->trade_id);
        sqlite3_bind_int64(q,2,t->offer_id);
        sqlite3_bind_int64(q,3,t->price_cents);
        sqlite3_bind_int64(q,4,t->item_id);
        if (finish(q)<0 || sqlite3_changes(db)!=1) return -1;
        q=prepare(db,"INSERT OR IGNORE INTO exchange_notice(recipient,thread,kind,version,price) "
            "SELECT buyer,id,3,0,?1 FROM conversation WHERE id=?2 UNION ALL SELECT seller,id,3,0,?1 FROM conversation WHERE id=?2");
        if(!q) return -1;
        sqlite3_bind_int64(q,1,t->price_cents); sqlite3_bind_int64(q,2,t->offer_id);
        if(finish(q)<0)return -1;
        /* Imported snapshots lack the original structured agreement. */
        if (old && (campus_freeze_agreement(db,s,t)<0 || campus_freeze_checks(db,t->trade_id,t->item_id)<0)) return -1;
    }
    return 0;
}
int campus_stage_core(const market_store *before, const market_store *after, unsigned city) {
    sqlite3 *db=after->runtime->db;
    if (campus_media_sync(db,before,after)<0 || sync_business(db,before,after,city)<0) return -1;
    return save_core(db,after);
}
void campus_refresh_badges(const market_store *s) {
    uint32_t *counts=s->runtime->unread;
    memset(counts,0,sizeof s->runtime->unread);
    for (size_t i=0;i<s->enhanced.notice_count;i++) {
        const mcm_notice *notice=&s->enhanced.notices[i];
        if (!notice->closed) counts[notice->user_id]++;
    }
}
size_t campus_publication_body_size(size_t city_payload_size) {
    if (!city_payload_size) return 0;
    size_t body=city_payload_size-1;
    if (body==424 || body==428 || campus_declared(body)) return body;
    if (body<MCM_CATEGORY_SUFFIX_SIZE) return 0;
    body-=MCM_CATEGORY_SUFFIX_SIZE;
    return body==424 || body==428 || campus_declared(body) ? body : 0;
}
int campus_save(const market_store *before, const market_store *after, const uint8_t *publication, size_t publication_size,
                const uint8_t *result) {
    sqlite3 *db=after->runtime->db;
    if (run(db,"BEGIN IMMEDIATE")<0) return -1;
    if (campus_stage_core(before,after,publication?publication[16]:0)<0) goto fail;
    if (publication) {
        size_t body_size=campus_publication_body_size(publication_size);
        if (!body_size || campus_bind_declarations(db,publication+17,body_size)<0) goto fail;
        if (publication_size!=body_size+1) {
            sqlite3_stmt *category=prepare(db,"INSERT INTO item_category(item,code) VALUES(?,?)");
            if (!category) goto fail;
            sqlite3_bind_int64(category,1,read32(result));
            sqlite3_bind_int(category,2,publication[17+body_size]);
            if (finish(category)<0) goto fail;
        }
        sqlite3_stmt *q=prepare(db,"INSERT INTO receipt VALUES(?,?,?,?)");
        sqlite3_bind_int64(q,1,read32(result+4));
        sqlite3_bind_blob(q,2,publication,16,SQLITE_STATIC);
        sqlite3_bind_blob(q,3,publication+16,(int)publication_size,SQLITE_STATIC);
        sqlite3_bind_blob(q,4,result,336,SQLITE_STATIC);
        if (finish(q)<0) goto fail;
    }
    if (run(db,"COMMIT")==0) { campus_refresh_badges(after); return 0; }
fail:
    run(db,"ROLLBACK");
    return -1;
}

static int resale_link(sqlite3 *db,uint32_t trade,uint32_t *item,int *returned) {
    sqlite3_stmt *q=prepare(db,"SELECT item FROM resale_source WHERE trade=?");
    if (!q) return -1;
    sqlite3_bind_int64(q,1,trade);
    int rc=sqlite3_step(q);
    *item=rc==SQLITE_ROW ? (uint32_t)sqlite3_column_int64(q,0) : 0;
    *returned=rc==SQLITE_ROW && sqlite3_column_type(q,0)==SQLITE_NULL;
    sqlite3_finalize(q);
    return (rc==SQLITE_ROW || rc==SQLITE_DONE) ? 0 : -1;
}

static int save_resale_link(sqlite3 *db,uint32_t trade,uint32_t item) {
    sqlite3_stmt *q=prepare(db,"INSERT INTO resale_source(trade,item) VALUES(?,NULLIF(?,0))");
    if (!q) return -1;
    sqlite3_bind_int64(q,1,trade);
    sqlite3_bind_int64(q,2,item);
    return finish(q);
}

static uint16_t restore_resale(market_store *candidate,uint32_t id) {
    sqlite3 *db=candidate->runtime->db;
    mcm_item *item=NULL;
    for (size_t i=0;i<candidate->item_count;i++)
        if (candidate->items[i].item_id==id) { item=&candidate->items[i]; break; }
    if (!item) return MCM_STATUS_INTERNAL_ERROR;
    if (item->state==MCM_ITEM_AVAILABLE) return 0;
    if (item->state!=MCM_ITEM_OFF_SHELF) return MCM_STATUS_INVALID_STATE;
    sqlite3_stmt *q=prepare(db,"SELECT 1 FROM incident_hold WHERE item=?");
    if (!q) return MCM_STATUS_INTERNAL_ERROR;
    sqlite3_bind_int64(q,1,id);
    int rc=sqlite3_step(q);
    sqlite3_finalize(q);
    if (rc==SQLITE_ROW) return MCM_STATUS_FORBIDDEN;
    if (rc!=SQLITE_DONE) return MCM_STATUS_INTERNAL_ERROR;
    int withdrawn;
    uint16_t status=manual_unlist_status(db,id,&withdrawn);
    if (status) return status;
    if (!withdrawn) return MCM_STATUS_INVALID_STATE;
    q=prepare(db,"DELETE FROM manual_unlist WHERE item=?");
    if (!q) return MCM_STATUS_INTERNAL_ERROR;
    sqlite3_bind_int64(q,1,id);
    if (finish(q)<0) return MCM_STATUS_INTERNAL_ERROR;
    item->state=MCM_ITEM_AVAILABLE;
    candidate->enhanced.revision++;
    return 0;
}

static int resale_condition_valid(const uint8_t *description) {
    static const char *const declarations[]={
        "【瑕疵声明：有已知瑕疵】", "【瑕疵声明：卖家确认无已知瑕疵】"
    };
    if (!deal_text_valid(description)) return 0;
    for (size_t i=0;i<sizeof declarations/sizeof declarations[0];i++) {
        size_t prefix=strlen(declarations[i]);
        if (!memcmp(description,declarations[i],prefix)) {
            const char *condition=(const char *)description+prefix;
            return condition[strspn(condition," \t\r\n")]!='\0';
        }
    }
    return 0;
}

uint16_t campus_resale(market_store *s,uint32_t user,const mcm_header *h,const uint8_t *p,
                       uint8_t *out,size_t cap,size_t *size) {
    if (!user) return MCM_STATUS_UNAUTHORIZED;
    uint8_t type=h->message_type;
    int publish=type==MCM_MSG_RESALE_PUBLISH;
    if ((!publish && h->payload_length!=4) ||
        (publish && h->payload_length!=434 && h->payload_length!=438))
        return MCM_STATUS_INVALID_MESSAGE;
    if (publish && (p[4]!=1 || p[5]==0 || p[5]>MCM_LOCATION_MACAU_OFFCAMPUS || p[6]>MCM_CATEGORY_MAX))
        return MCM_STATUS_INVALID_MESSAGE;
    uint32_t id=read32(p), linked=0;
    const mcm_trade *source=NULL;
    for (size_t i=0;i<s->trade_count;i++)
        if (s->trades[i].trade_id==id) { source=&s->trades[i]; break; }
    if (!source) return MCM_STATUS_NOT_FOUND;
    if (source->buyer_id!=user) return MCM_STATUS_FORBIDDEN;
    if (source->state!=MCM_TRADE_COMPLETED) return MCM_STATUS_INVALID_STATE;
    mcm_header response=*h;
    response.flags=MCM_FLAGS_SUCCESS;
    response.payload_length=type==MCM_MSG_RESALE_RETURN ? 0 : 4;
    *size=MCM_HEADER_SIZE+response.payload_length;
    if (cap<*size || mcm_encode_header(&response,out,cap)!=MCM_CODEC_OK)
        return MCM_STATUS_INTERNAL_ERROR;

    sqlite3 *db=s->runtime->db;
    if (type==MCM_MSG_RESALE_STATUS) {
        int returned;
        if (resale_link(db,id,&linked,&returned)<0) return MCM_STATUS_INTERNAL_ERROR;
        if (returned) return MCM_STATUS_INVALID_STATE;
        put32(out+MCM_HEADER_SIZE,linked);
        return 0;
    }
    if (run(db,"BEGIN IMMEDIATE")<0) return MCM_STATUS_INTERNAL_ERROR;
    market_store *candidate=NULL;
    uint16_t status=MCM_STATUS_INTERNAL_ERROR;
    int returned;
    if (resale_link(db,id,&linked,&returned)<0) goto fail;
    if (type==MCM_MSG_RESALE_RETURN) {
        if (linked) { status=MCM_STATUS_INVALID_STATE; goto fail; }
        if (!returned && save_resale_link(db,id,0)<0) goto fail;
    } else {
        if (returned) { status=MCM_STATUS_INVALID_STATE; goto fail; }
        if (publish && linked) {
            /* The source itself is the durable idempotency key. */
            put32(out+MCM_HEADER_SIZE,linked);
        } else {
            if (!publish && !linked) { status=MCM_STATUS_INVALID_STATE; goto fail; }
            status=campus_publish_guard(db,user);
            if (status) goto fail;
            status=MCM_STATUS_INTERNAL_ERROR;
            candidate=malloc(sizeof *candidate);
            if (!candidate) goto fail;
            *candidate=*s;
            if (publish) {
                mcm_header post=*h;
                post.message_type=MCM_MSG_POST_PHOTOS;
                const uint8_t *body=p+7;
                size_t length=h->payload_length-7;
                if (!resale_condition_valid(body+64) || !campus_declarations_valid(body,length) ||
                    !memchr(body+length-3,1,3)) {
                    status=MCM_STATUS_INVALID_MESSAGE;
                    goto fail;
                }
                post.payload_length=(uint32_t)length-3;
                uint8_t reply[MCM_MAX_FRAME_SIZE];
                size_t ignored;
                status=market_dispatch(candidate,user,&post,body,reply,sizeof reply,&ignored);
                if (status) goto fail;
                status=MCM_STATUS_INTERNAL_ERROR;
                linked=read32(reply+MCM_HEADER_SIZE);
                if (campus_stage_core(s,candidate,p[5])<0 ||
                    campus_bind_declarations(db,body,length)<0 ||
                    save_resale_link(db,id,linked)<0) goto fail;
                if (p[6]) {
                    sqlite3_stmt *q=prepare(db,"INSERT INTO item_category(item,code) VALUES(?,?)");
                    if (!q) goto fail;
                    sqlite3_bind_int64(q,1,linked);
                    sqlite3_bind_int(q,2,p[6]);
                    if (finish(q)<0) goto fail;
                }
            } else {
                status=restore_resale(candidate,linked);
                if (status) goto fail;
                status=MCM_STATUS_INTERNAL_ERROR;
                if (campus_stage_core(s,candidate,0)<0) goto fail;
            }
            put32(out+MCM_HEADER_SIZE,linked);
        }
    }
    if (run(db,"COMMIT")<0) goto fail;
    if (candidate) {
        *s=*candidate;
        campus_refresh_badges(s);
        free(candidate);
    }
    return 0;
fail:
    run(db,"ROLLBACK");
    free(candidate);
    return status;
}

static const char mail_schema[]=
    "CREATE TABLE IF NOT EXISTS case_mail(event_id TEXT NOT NULL,recipient INTEGER NOT NULL,"
    "state TEXT NOT NULL DEFAULT 'queued',attempts INTEGER NOT NULL DEFAULT 0,next_attempt INTEGER NOT NULL DEFAULT 0,"
    "PRIMARY KEY(event_id,recipient));"
    "CREATE INDEX IF NOT EXISTS case_mail_due ON case_mail(next_attempt) WHERE state!='sent';";

static const char password_schema[]=
    "CREATE TABLE IF NOT EXISTS student_password(email TEXT PRIMARY KEY REFERENCES identity(email),salt BLOB NOT NULL,verifier BLOB NOT NULL);"
    "CREATE TABLE IF NOT EXISTS pending_password(digest BLOB PRIMARY KEY,salt BLOB NOT NULL,verifier BLOB NOT NULL);";

static const char schema[]=
    "CREATE TABLE IF NOT EXISTS campus_meta(id INTEGER PRIMARY KEY CHECK(id=1),instance BLOB NOT NULL);"
    "INSERT OR IGNORE INTO campus_meta VALUES(1,randomblob(16));"
    "CREATE TABLE IF NOT EXISTS core(id INTEGER PRIMARY KEY CHECK(id=1),body BLOB NOT NULL);"
    "CREATE TABLE IF NOT EXISTS catalog(id INTEGER PRIMARY KEY,seller INTEGER,state INTEGER,city INTEGER,body BLOB NOT NULL,title TEXT,description TEXT,price INTEGER);"
    "CREATE TABLE IF NOT EXISTS item_category(item INTEGER PRIMARY KEY REFERENCES catalog(id),code INTEGER NOT NULL CHECK(code BETWEEN 1 AND 8));"
    "CREATE TABLE IF NOT EXISTS manual_unlist(item INTEGER PRIMARY KEY REFERENCES catalog(id));"
    "CREATE INDEX IF NOT EXISTS catalog_city ON catalog(city,state,id);"
    "CREATE INDEX IF NOT EXISTS catalog_seller ON catalog(seller,id);"
    "CREATE TABLE IF NOT EXISTS conversation(id INTEGER PRIMARY KEY,item INTEGER,seller INTEGER,buyer INTEGER);"
    "CREATE TABLE IF NOT EXISTS exchange_notice(id INTEGER PRIMARY KEY,recipient INTEGER NOT NULL,thread INTEGER NOT NULL,"
    "kind INTEGER NOT NULL,version INTEGER NOT NULL,price INTEGER NOT NULL,closed INTEGER NOT NULL DEFAULT 0,UNIQUE(recipient,thread,kind,version));"
    "CREATE INDEX IF NOT EXISTS exchange_notice_owner ON exchange_notice(recipient,closed);"
    "CREATE TABLE IF NOT EXISTS order_terms(id INTEGER PRIMARY KEY,thread INTEGER REFERENCES conversation(id),price INTEGER,city INTEGER,body BLOB NOT NULL);"
    "CREATE TABLE IF NOT EXISTS resale_source(trade INTEGER PRIMARY KEY REFERENCES order_terms(id),"
    "item INTEGER UNIQUE REFERENCES catalog(id));"
    "CREATE TABLE IF NOT EXISTS meeting(trade INTEGER PRIMARY KEY REFERENCES order_terms(id),"
    "version INTEGER NOT NULL CHECK(version BETWEEN 1 AND 4294967295),area INTEGER NOT NULL CHECK(area BETWEEN 1 AND 3),"
    "place TEXT NOT NULL,time TEXT NOT NULL,buyer_confirmed INTEGER NOT NULL CHECK(buyer_confirmed IN(0,1)),"
    "seller_confirmed INTEGER NOT NULL CHECK(seller_confirmed IN(0,1)),changed_place INTEGER NOT NULL CHECK(changed_place IN(0,1)),"
    "changed_time INTEGER NOT NULL CHECK(changed_time IN(0,1)));"
    "CREATE TABLE IF NOT EXISTS message(id INTEGER PRIMARY KEY CHECK(id BETWEEN 1 AND 4294967295),thread INTEGER REFERENCES conversation(id),sender INTEGER,nonce BLOB,body BLOB NOT NULL,UNIQUE(thread,sender,nonce));"
    "CREATE INDEX IF NOT EXISTS message_page ON message(thread,id);"
    "CREATE TABLE IF NOT EXISTS receipt(owner INTEGER,nonce BLOB,payload BLOB,result BLOB NOT NULL,PRIMARY KEY(owner,nonce));"
    "CREATE TABLE IF NOT EXISTS identity(email TEXT PRIMARY KEY,name TEXT UNIQUE COLLATE NOCASE,uid INTEGER UNIQUE);"
    "CREATE TABLE IF NOT EXISTS legacy_account(name TEXT PRIMARY KEY COLLATE NOCASE,uid INTEGER UNIQUE,salt BLOB,verifier BLOB);"
    "CREATE TABLE IF NOT EXISTS case_event(trade INTEGER,version INTEGER,actor INTEGER,nonce BLOB,input BLOB,result BLOB NOT NULL,created INTEGER DEFAULT(unixepoch()),PRIMARY KEY(trade,version),UNIQUE(trade,actor,nonce));"
    "CREATE TABLE IF NOT EXISTS case_assignment(trade INTEGER,version INTEGER,staff INTEGER,decision TEXT,PRIMARY KEY(trade,version),FOREIGN KEY(trade,version) REFERENCES case_event(trade,version));"
    "CREATE TABLE IF NOT EXISTS case_access(trade INTEGER,version INTEGER,staff INTEGER,action TEXT,at INTEGER DEFAULT(unixepoch()));"
    "CREATE TABLE IF NOT EXISTS ticket(digest BLOB PRIMARY KEY,email TEXT,name TEXT,purpose TEXT,expires INTEGER);";

/* Canonicalize before choosing the owner lock and the WAL/shm directory. */
static char *database_path(const char *path) {
    int file=open(path,O_CREAT|O_RDWR|O_NONBLOCK,0600);
    if (file<0) return NULL;
    struct stat info;
    char *canonical=NULL;
    if (fstat(file,&info)==0) {
        if (!S_ISREG(info.st_mode) || info.st_nlink!=1) {
            fprintf(stderr,"Campus database must be a regular file with one hard link\n");
            errno=EINVAL;
        } else {
            canonical=realpath(path,NULL);
        }
    }
    /* Close before SQLite acquires its own POSIX byte-range locks. */
    int saved=errno;
    close(file);
    errno=saved;
    return canonical;
}

static int lock_database(const char *canonical) {
    size_t n=strlen(canonical);
    char *lock=malloc(n+6);
    if (!lock) return -1;
    memcpy(lock,canonical,n);
    memcpy(lock+n,".lock",6);
    int fd=open(lock,O_CREAT|O_RDWR|O_NOFOLLOW,0600);
    free(lock);
    if (fd<0) return -1;
    struct flock owner={.l_type=F_WRLCK,.l_whence=SEEK_SET};
    if (fcntl(fd,F_SETLK,&owner)<0) {
        close(fd);
        return -1;
    }
    return fd;
}

static int compatible_database(sqlite3 *db) {
    sqlite3_stmt *q=prepare(db,"SELECT application_id,user_version,(SELECT count(*) FROM sqlite_master) "
                              "FROM pragma_application_id,pragma_user_version");
    int valid=0;
    if (sqlite3_step(q)==SQLITE_ROW) {
        int app=sqlite3_column_int(q,0), version=sqlite3_column_int(q,1);
        valid=(app==0 && version==0 && sqlite3_column_int(q,2)==0) ||
              (app==0x4d434d31 && version==1);
    }
    sqlite3_finalize(q);
    return valid;
}

/* Earlier catalogs allow three category codes. Preserve their numeric meaning. */
static int listing_schema(sqlite3 *db) {
    sqlite3_stmt *q=prepare(db,"SELECT sql FROM sqlite_master WHERE type='table' AND name='item_category'");
    if (!q) return -1;
    int old=sqlite3_step(q)==SQLITE_ROW && strstr((const char *)sqlite3_column_text(q,0),"BETWEEN 1 AND 3");
    sqlite3_finalize(q);
    if (old && run(db,"ALTER TABLE item_category RENAME TO old_item_category;"
        "CREATE TABLE item_category(item INTEGER PRIMARY KEY REFERENCES catalog(id),code INTEGER NOT NULL CHECK(code BETWEEN 1 AND 8));"
        "INSERT INTO item_category SELECT item,code FROM old_item_category;DROP TABLE old_item_category;")<0) return -1;
    return run(db,"CREATE TABLE IF NOT EXISTS nickname_usage(uid INTEGER PRIMARY KEY,month TEXT NOT NULL,used INTEGER NOT NULL);"
        "CREATE TABLE IF NOT EXISTS listing_revision(item INTEGER PRIMARY KEY REFERENCES catalog(id),version INTEGER NOT NULL);"
        "CREATE TABLE IF NOT EXISTS listing_history(item INTEGER,version INTEGER,city INTEGER,category INTEGER,body BLOB NOT NULL,"
        "declarations TEXT,updated INTEGER DEFAULT(unixepoch()),PRIMARY KEY(item,version));");
}
/* Catalog only. Keep subscriptions literal, and apply synonyms before paging. */
static void search_key(char *out,const char *in) {
    static const char *const words[][2]={
        {"臺燈","台灯"},{"台燈","台灯"},{"臺灯","台灯"},{"閱讀燈","台灯"},{"阅读灯","台灯"},
        {"檯燈","台灯"},{"檯灯","台灯"},{"书桌灯","台灯"},{"桌灯","台灯"},
        {"課本","教材"},{"课本","教材"},{"教科書","教材"},{"教科书","教材"},
        {"馬克杯","杯子"},{"马克杯","杯子"},{"水杯","杯子"},{"燈","灯"},{"書","书"},
        {"機","机"},{"電","电"},{"腦","脑"},{"藍","蓝"},{"車","车"},{"筆","笔"},
        {"運","运"},{"動","动"},{"學","学"},{"習","习"},{"網","网"},{"絡","络"},
        {"線","线"},{"數","数"},{"據","据"},{"鍵","键"},{"盤","盘"},{"氣","气"},
        {"風","风"},{"體","体"},{"類","类"},{"簡","简"},{"單","单"},{"舊","旧"}
    };
    /* All replacements are no longer than the input in UTF-8. */
    while (*in) {
        const char *start=in;
        if ((unsigned char)*in>=128) for (size_t i=0;i<sizeof words/sizeof words[0];i++) {
            size_t len=strlen(words[i][0]);
            if (!strncmp(in,words[i][0],len)) {
                size_t n=strlen(words[i][1]);
                memcpy(out,words[i][1],n);
                out+=n;in+=len;break;
            }
        }
        if (start==in) *out++=*in++;
    }
    *out=0;
}
static void catalog_match(sqlite3_context *ctx,int count,sqlite3_value **args) {
    (void)count;
    const char *hay=(const char *)sqlite3_value_text(args[0]), *term=(const char *)sqlite3_value_text(args[1]);
    char h[328], t[257];
    if (!hay || !term || strlen(hay)>=sizeof h || strlen(term)>=sizeof t) { sqlite3_result_int(ctx,0);return; }
    search_key(h,hay);search_key(t,term);
    int yes=strstr(hay,term)!=NULL || strstr(h,t)!=NULL;
    /* A student may describe purpose + object without typing a space. */
    if (!yes && !strncmp(t,"宿舍",6) && t[6])
        yes=strstr(h,"宿舍") && strstr(h,t+6);
    sqlite3_result_int(ctx,yes);
}
int campus_open(market_store *s,const char *path) {
    sqlite3 *db=NULL;
    char *canonical=database_path(path);
    if (!canonical) return -1;
    int fd=lock_database(canonical);
    if (fd<0) { free(canonical); return -1; }
    mode_t previous=umask(0077);
    int rc=sqlite3_open(canonical,&db);
    umask(previous);
    int ready=rc==SQLITE_OK && compatible_database(db) && chmod(canonical,0600)==0;
    free(canonical);
    if (!ready) goto fail;
    sqlite3_busy_timeout(db,2000);
    if (sqlite3_create_function(db,"catalog_match",2,SQLITE_UTF8|SQLITE_DETERMINISTIC,NULL,catalog_match,NULL,NULL)!=SQLITE_OK) goto fail;
    if (run(db,"PRAGMA foreign_keys=ON; PRAGMA journal_mode=WAL; PRAGMA synchronous=FULL; BEGIN IMMEDIATE")<0 ||
        run(db,schema)<0 || listing_schema(db)<0 || run(db,password_schema)<0 || campus_media_schema(db)<0 || campus_checks_schema(db)<0 || campus_contacts_schema(db)<0 || run(db,mail_schema)<0 || campus_move_schema(db)<0 || campus_wanted_schema(db)<0 || campus_rental_schema(db)<0 || campus_wishes_schema(db)<0 || campus_safety_schema(db)<0 || campus_incident_schema(db)<0 || run(db,"PRAGMA application_id=0x4d434d31; PRAGMA user_version=1")<0) goto fail;
    sqlite3_stmt *q=prepare(db,"SELECT body FROM core WHERE id=1");
    rc=sqlite3_step(q);
    if (rc==SQLITE_ROW) {
        rc=snapshot_decode(sqlite3_column_blob(q,0),(size_t)sqlite3_column_bytes(q,0),s);
        sqlite3_finalize(q);
        if (rc<0) goto fail;
    } else {
        sqlite3_finalize(q);
        if (rc!=SQLITE_DONE || snapshot_load(s->runtime->snapshot_path,s)<0 || sync_business(db,NULL,s,0)<0) goto fail;
        for (size_t i=0;i<s->enhanced.message_count;i++) {
            const mcm_message *m=&s->enhanced.messages[i];
            q=prepare(db,"INSERT INTO message VALUES(?,?,?,?,?)");
            sqlite3_bind_int64(q,1,(sqlite3_int64)i+1);
            sqlite3_bind_int64(q,2,m->offer_id);
            sqlite3_bind_int64(q,3,m->sender_id);
            sqlite3_bind_blob(q,4,m->nonce,16,SQLITE_STATIC);
            sqlite3_bind_blob(q,5,m->text,256,SQLITE_STATIC);
            if (finish(q)<0) goto fail;
        }
        s->enhanced.message_count=0;
        if (save_core(db,s)<0) goto fail;
    }
    if (campus_media_sync(db,NULL,s)<0 || campus_incident_upgrade(db,s)<0 || run(db,"DELETE FROM legacy_account")<0) goto fail;
    for (size_t i=0;i<s->enhanced.account_count;i++) {
        const mcm_local_account *a=&s->enhanced.accounts[i];
        q=prepare(db,"INSERT INTO legacy_account SELECT ?1,?2,?3,?4 WHERE NOT EXISTS(SELECT 1 FROM identity WHERE uid=?2)");
        sqlite3_bind_text(q,1,a->username,-1,SQLITE_STATIC);
        sqlite3_bind_int64(q,2,(sqlite3_int64)(MCM_FIRST_LOCAL_USER+i));
        sqlite3_bind_blob(q,3,a->salt,16,SQLITE_STATIC); sqlite3_bind_blob(q,4,a->verifier,32,SQLITE_STATIC);
        if (finish(q)<0) goto fail;
    }
    if (run(db,"COMMIT")<0) goto fail;
    campus_refresh_badges(s);
    s->runtime->verified_media=campus_media_ready;
    s->runtime->db=db;
    s->runtime->owner_lock=fd;
    return 0;
fail:
    fprintf(stderr,"Campus database: %s\n",db?sqlite3_errmsg(db):"open failed");
    sqlite3_close(db); close(fd); errno=EIO; return -1;
}

uint16_t campus_replay(sqlite3 *db,uint32_t user,const uint8_t *key,const uint8_t *payload,size_t payload_size,uint8_t *out) {
    sqlite3_stmt *q=prepare(db,"SELECT payload,result FROM receipt WHERE owner=? AND nonce=?");
    sqlite3_bind_int64(q,1,user); sqlite3_bind_blob(q,2,key,16,SQLITE_STATIC);
    int rc=sqlite3_step(q);
    uint16_t status=MCM_STATUS_INTERNAL_ERROR;
    if (rc==SQLITE_DONE) status=MCM_STATUS_NOT_FOUND;
    int stored_size=sqlite3_column_bytes(q,0);
    /* The location byte prefixes the photo post, including optional media declarations. */
    size_t body_size=campus_publication_body_size((size_t)stored_size);
    if (rc==SQLITE_ROW && body_size && sqlite3_column_bytes(q,1)==336) {
        if (payload && (payload_size!=(size_t)stored_size || memcmp(payload,sqlite3_column_blob(q,0),payload_size))) status=MCM_STATUS_CONFLICT;
        else {
            const uint8_t *saved=sqlite3_column_blob(q,0);
            if (payload) memcpy(out,sqlite3_column_blob(q,1),336);
            else {
                out[0]=saved[0]; memcpy(out+1,sqlite3_column_blob(q,1),336);
                memcpy(out+337,saved+325,100);
                out[437]=(size_t)stored_size!=body_size+1 ? saved[body_size+1] : 0;
            }
            status=0;
        }
    }
    sqlite3_finalize(q);
    return status;
}

static uint16_t messages(sqlite3 *db,uint32_t id,uint32_t after,int with_time,uint8_t *body,size_t *length) {
    const size_t row_size=with_time ? 268u : 264u;
    sqlite3_stmt *q=prepare(db,with_time ?
        "SELECT m.id,m.sender,m.body,t.created FROM message m LEFT JOIN message_clock t ON t.message=m.id "
        "WHERE m.thread=? AND m.id>? ORDER BY m.id LIMIT 16" :
        "SELECT id,sender,body FROM message WHERE thread=? AND id>? ORDER BY id LIMIT 16");
    if (!q) return MCM_STATUS_INTERNAL_ERROR;
    sqlite3_bind_int64(q,1,id); sqlite3_bind_int64(q,2,after);
    int rc;
    while ((rc=sqlite3_step(q))==SQLITE_ROW) {
        if (*length+row_size>MCM_MAX_PAYLOAD_SIZE) { body[23]=1; break; }
        if (sqlite3_column_bytes(q,2)!=256) { sqlite3_finalize(q); return MCM_STATUS_INTERNAL_ERROR; }
        uint8_t *next=body+*length;
        put32(next,(uint32_t)sqlite3_column_int64(q,0));
        put32(next+4,(uint32_t)sqlite3_column_int64(q,1));
        memcpy(next+8,sqlite3_column_blob(q,2),256);
        if (with_time) put32(next+264,(uint32_t)sqlite3_column_int64(q,3));
        *length+=row_size;
    }
    sqlite3_finalize(q);
    return rc==SQLITE_DONE || rc==SQLITE_ROW ? 0 : MCM_STATUS_INTERNAL_ERROR;
}
/* Called within the transaction that owns the ordinary or structured chat operation. */
uint16_t campus_insert_message(sqlite3 *db,uint32_t user,uint32_t other,const uint8_t *p,const uint8_t *delivery_text,uint8_t *body) {
    sqlite3_stmt *q;
    uint16_t status=campus_contact_delivery(db,user,other,delivery_text);
    if (!status) {
        q=prepare(db,"INSERT INTO message(thread,sender,nonce,body) VALUES(?,?,?,?)");
        sqlite3_bind_int64(q,1,read32(p)); sqlite3_bind_int64(q,2,user);
        sqlite3_bind_blob(q,3,p+4,16,SQLITE_STATIC); sqlite3_bind_blob(q,4,p+20,256,SQLITE_STATIC);
        if (finish(q)<0) status=MCM_STATUS_INTERNAL_ERROR;
        else {
            uint32_t mid=(uint32_t)sqlite3_last_insert_rowid(db);
            q=prepare(db,"INSERT INTO message_clock(message,created) VALUES(?,?)");
            sqlite3_bind_int64(q,1,mid); sqlite3_bind_int64(q,2,move_now());
            if (finish(q)<0) status=MCM_STATUS_INTERNAL_ERROR;
            if (!status && p[20]==1) {
                status=campus_media_ready(db,user,(const char *)p+21);
                if (!status) status=campus_media_bind_message(db,user,read32(p),mid,(const char *)p+21);
            }
            put32(body,mid);
        }
    }
    return status;
}
static uint16_t append_message(sqlite3 *db,uint32_t user,const uint8_t *p,int writable,uint8_t *body) {
    const uint8_t zeros[16]={0};
    if (!memcmp(p+4,zeros,16) || (p[20]!=1 && !deal_text_valid(p+20))) return MCM_STATUS_INVALID_MESSAGE;
    sqlite3_stmt *q=prepare(db,"SELECT id,body FROM message WHERE thread=? AND sender=? AND nonce=?");
    sqlite3_bind_int64(q,1,read32(p)); sqlite3_bind_int64(q,2,user); sqlite3_bind_blob(q,3,p+4,16,SQLITE_STATIC);
    int rc=sqlite3_step(q);
    if (rc==SQLITE_ROW) {
        int same=sqlite3_column_bytes(q,1)==256 && !memcmp(sqlite3_column_blob(q,1),p+20,256);
        put32(body,(uint32_t)sqlite3_column_int64(q,0));
        sqlite3_finalize(q);
        return same?0:MCM_STATUS_CONFLICT;
    }
    sqlite3_finalize(q);
    if (rc!=SQLITE_DONE) return MCM_STATUS_INTERNAL_ERROR;
    if (!writable) return MCM_STATUS_INVALID_STATE;
    uint32_t seller=read32(body+4), buyer=read32(body+8);
    if (run(db,"BEGIN IMMEDIATE")<0) return MCM_STATUS_INTERNAL_ERROR;
    uint16_t status=campus_insert_message(db,user,user==seller?buyer:seller,p,p[20]==1 ? NULL : p+20,body);
    /* The first rejected send starts its cooldown. Other rejections have no side effects. */
    if (!status || status==MCM_STATUS_CONTACT_COOLDOWN) {
        if (run(db,"COMMIT")==0) return status;
        status=MCM_STATUS_INTERNAL_ERROR;
    }
    run(db,"ROLLBACK");
    return status;
}
static uint16_t catalog_page(sqlite3 *db,uint32_t user,const uint8_t *p,int extended,int categorized,uint8_t *body,size_t *n) {
    uint32_t before=read32(p);
    /* Scope 0 is available only, 1 is the owner's listings, 2 is the public feed. */
    unsigned city=p[4],scope=p[5],limit=p[6];
    if (city>MCM_LOCATION_MACAU_OFFCAMPUS || scope>2 || !limit || limit>8 || p[7]>1) return MCM_STATUS_INVALID_MESSAGE;
    sqlite3_stmt *q=prepare(db,
        "WITH RECURSIVE words(term,rest) AS (SELECT '',?1||' ' UNION ALL "
        "SELECT substr(rest,1,instr(rest,' ')-1),substr(rest,instr(rest,' ')+1) FROM words WHERE rest<>'') "
        "SELECT c.id,c.city,c.body,m.batch,k.code FROM catalog c LEFT JOIN move_current m ON m.item=c.id LEFT JOIN item_category k ON k.item=c.id WHERE c.id<?2 AND (?3=0 OR city=?3 OR (?3=1 AND city IN (3,4))) AND "
        "((?4=0 AND state=1) OR (?4=1 AND seller=?5) OR (?4=2 AND state IN (1,2))) AND "
        "(?6=0 OR price<=?6 OR (?8 AND price IS NULL)) AND "
        "NOT EXISTS(SELECT 1 FROM words WHERE term<>'' AND catalog_match(lower(title||' '||description),lower(term))=0) "
        "AND (?12=0 OR k.code=?12) AND (?9=0 OR (c.state=1 AND EXISTS (SELECT 1 FROM move_window w "
        "JOIN move_batch b ON b.id=w.batch WHERE w.batch=m.batch AND "
        "max(?9,?11,w.start)<min(?10,b.deadline,w.end)))) ORDER BY c.id DESC LIMIT ?7");
    if (!q) return MCM_STATUS_INTERNAL_ERROR;
    sqlite3_bind_int(q,12,categorized ? p[276] : 0);
    sqlite3_bind_text(q,1,(const char *)p+12,-1,SQLITE_STATIC);
    sqlite3_bind_int64(q,2,before?(sqlite3_int64)before:INT64_C(4294967296));
    sqlite3_bind_int(q,3,(int)city); sqlite3_bind_int(q,4,(int)scope);
    sqlite3_bind_int64(q,5,user); sqlite3_bind_int64(q,6,read32(p+8)); sqlite3_bind_int(q,7,(int)limit+1);
    sqlite3_bind_int(q,8,p[7]);
    sqlite3_bind_int64(q,9,extended ? read32(p+268) : 0);
    sqlite3_bind_int64(q,10,extended ? read32(p+272) : 0);
    sqlite3_bind_int64(q,11,extended && read32(p+268) ? move_now() : 0);
    *n=8; uint32_t last=0;
    int rc;
    while ((rc=sqlite3_step(q))==SQLITE_ROW) {
        if (body[5]==limit) { put32(body,last); break; }
        if (sqlite3_column_bytes(q,2)!=436) { sqlite3_finalize(q); return MCM_STATUS_INTERNAL_ERROR; }
        body[*n]=(uint8_t)sqlite3_column_int(q,1);
        memcpy(body+*n+1,sqlite3_column_blob(q,2),436);
        if (extended && sqlite3_column_type(q,3)!=SQLITE_NULL) body[7]|=(uint8_t)(1u << body[5]);
        last=(uint32_t)sqlite3_column_int64(q,0); body[5]++; *n+=437;
        if (categorized) body[(*n)++]=(uint8_t)sqlite3_column_int(q,4);
    }
    sqlite3_finalize(q);
    return rc==SQLITE_DONE || rc==SQLITE_ROW ? 0 : MCM_STATUS_INTERNAL_ERROR;
}
/* The login name in the core snapshot and the email directory change together.
 * Existing sessions, offers and messages all refer to the immutable user ID. */
static uint16_t profile(market_store *s,uint32_t uid,const uint8_t *p,size_t len,uint8_t *body,size_t *n) {
    sqlite3 *db=s->runtime->db;
    if (uid<MCM_FIRST_LOCAL_USER || uid-MCM_FIRST_LOCAL_USER>=s->enhanced.account_count) return MCM_STATUS_FORBIDDEN;
    if (len && (len!=16 || !account_name_valid((const char *)p))) return MCM_STATUS_INVALID_MESSAGE;
    if (run(db,"BEGIN IMMEDIATE")<0) return MCM_STATUS_INTERNAL_ERROR;
    market_store *next=NULL;
    uint16_t status=MCM_STATUS_INTERNAL_ERROR;
    sqlite3_stmt *q=prepare(db,"SELECT name,coalesce(used,0),lower(substr(email,1,instr(email,'@')-1)),"
        "strftime('%Y-%m','now','+8 hours') FROM identity LEFT JOIN nickname_usage u ON u.uid=identity.uid "
        "AND u.month=strftime('%Y-%m','now','+8 hours') WHERE identity.uid=?");
    if (!q) goto fail;
    sqlite3_bind_int64(q,1,uid);
    if (sqlite3_step(q)!=SQLITE_ROW || sqlite3_column_bytes(q,0)>15) {sqlite3_finalize(q);goto fail;}
    unsigned used=sqlite3_column_int(q,1);
    memcpy(body,sqlite3_column_text(q,0),sqlite3_column_bytes(q,0));
    int private_name=len && !sqlite3_stricmp((const char *)p,(const char *)sqlite3_column_text(q,2));
    char month[8]={0}; memcpy(month,sqlite3_column_text(q,3),7);
    sqlite3_finalize(q);
    if (len && sqlite3_stricmp((const char *)p,(const char *)body)) {
        if (private_name || session_name_reserved((const char *)p)) { status=MCM_STATUS_INVALID_MESSAGE;goto fail; }
        if (used>=3) { status=MCM_STATUS_RESOURCE_LIMIT;goto fail; }
        for (size_t i=0;i<s->enhanced.account_count;i++)
            if (!sqlite3_stricmp(s->enhanced.accounts[i].username,(const char *)p)) {status=MCM_STATUS_CONFLICT;goto fail;}
        next=malloc(sizeof *next);
        if (!next) goto fail;
        *next=*s;
        memcpy(next->enhanced.accounts[uid-MCM_FIRST_LOCAL_USER].username,p,16);
        next->enhanced.revision++;
        q=prepare(db,"UPDATE identity SET name=? WHERE uid=?");
        if (!q) goto fail;
        sqlite3_bind_text(q,1,(const char *)p,-1,SQLITE_STATIC);sqlite3_bind_int64(q,2,uid);
        if (finish(q)<0 || sqlite3_changes(db)!=1) goto fail;
        q=prepare(db,"INSERT OR REPLACE INTO nickname_usage VALUES(?,?,?)");
        if (!q) goto fail;
        sqlite3_bind_int64(q,1,uid);sqlite3_bind_text(q,2,month,-1,SQLITE_TRANSIENT);sqlite3_bind_int(q,3,++used);
        if (finish(q)<0 || save_core(db,next)<0) goto fail;
        memcpy(body,p,16);
    }
    if (run(db,"COMMIT")<0) goto fail;
    if (next) *s=*next;
    free(next); body[16]=(uint8_t)(3-used);*n=17;return 0;
fail:
    run(db,"ROLLBACK");free(next);return status;
}

/* Edit in place. The caller must have opened the current revision. A winning
 * reservation, stale tab or rejected media change leaves the whole item intact. */
static uint16_t edit_listing(market_store *s,uint32_t uid,const uint8_t *wire,size_t len,uint8_t *out,size_t *n) {
    if (len<10 || !campus_declarations_valid(wire+10,len-10) || wire[8]<1 ||
        wire[8]>MCM_LOCATION_MACAU_OFFCAMPUS || wire[9]>MCM_CATEGORY_MAX) return MCM_STATUS_INVALID_MESSAGE;
    const uint8_t *p=wire+10;
    uint32_t id=read32(wire), version=read32(wire+4);
    size_t index=0;
    while(index<s->item_count && s->items[index].item_id!=id) index++;
    if (index==s->item_count) return MCM_STATUS_NOT_FOUND;
    if (s->items[index].seller_id!=uid) return MCM_STATUS_FORBIDDEN;
    if (s->items[index].state!=MCM_ITEM_AVAILABLE) return MCM_STATUS_INVALID_STATE;
    sqlite3 *db=s->runtime->db;
    uint16_t status=campus_publish_guard(db,uid);
    if (status) return status;
    market_store *next=malloc(sizeof *next);
    if(!next) return MCM_STATUS_INTERNAL_ERROR;
    *next=*s;
    mcm_item *item=&next->items[index];
    memcpy(item->title,p,64);memcpy(item->description,p+64,256);
    item->price_cents=read32(p+320);
    item->expected_max_cents=len==441?read32(p+424):0;
    if ((len==437 && !item->price_cents) || (len==441 && item->price_cents && !item->expected_max_cents)
        || mcm_encode_ext_item(item,out,336)!=MCM_CODEC_OK) { free(next);return MCM_STATUS_INVALID_MESSAGE; }
    if(run(db,"BEGIN IMMEDIATE")<0) {free(next);return MCM_STATUS_INTERNAL_ERROR;}
    status=MCM_STATUS_INTERNAL_ERROR;
    sqlite3_stmt *q=prepare(db,"SELECT city,coalesce((SELECT version FROM listing_revision WHERE item=?1),0),"
        "EXISTS(SELECT 1 FROM resale_source WHERE item=?1),EXISTS(SELECT 1 FROM move_current WHERE item=?1) FROM catalog WHERE id=?1");
    if(!q) goto fail;
    sqlite3_bind_int64(q,1,id);
    if(sqlite3_step(q)!=SQLITE_ROW) {sqlite3_finalize(q);goto fail;}
    unsigned city=sqlite3_column_int(q,0);
    int stale=(uint32_t)sqlite3_column_int64(q,1)!=version;
    int resale=sqlite3_column_int(q,2), batch=sqlite3_column_int(q,3);
    sqlite3_finalize(q);
    if(stale || version==UINT32_MAX) {status=MCM_STATUS_CONFLICT;goto fail;}
    if(batch && city!=wire[8]) {status=MCM_STATUS_INVALID_STATE;goto fail;}
    if(batch) {
        status=campus_move_check_open(db,id);
        if(status) goto fail;
        status=MCM_STATUS_INTERNAL_ERROR;
    }
    if(resale && (!memchr(wire+len-3,1,p[324]) || !resale_condition_valid(p+64))) {status=MCM_STATUS_INVALID_MESSAGE;goto fail;}
    int material=city!=wire[8] || memcmp(s->items[index].title,item->title,64) ||
        memcmp(s->items[index].description,item->description,256) ||
        item->price_cents!=s->items[index].price_cents || item->expected_max_cents!=s->items[index].expected_max_cents;
    mcm_enhanced *e=&next->enhanced;
    unsigned old_count=0;
    for (size_t i=0;i<e->image_count;i++) {
        mcm_image_ref *r=&e->images[i];
        if(r->item_id!=id) continue;
        old_count++;
        material|=r->position>=p[324] || memcmp(r->ref,p+325+33*r->position,33)!=0;
        r->item_id=0; r->position=0;
    }
    material|=old_count!=p[324];
    for(unsigned i=0;i<3;i++) {
        const uint8_t *ref=p+325+33*i;
        if(i>=p[324]) {
            const uint8_t zero[33]={0};
            if(memcmp(ref,zero,33)){status=MCM_STATUS_INVALID_MESSAGE;goto fail;}
            continue;
        }
        size_t j=0;
        while(j<e->image_count && memcmp(e->images[j].ref,ref,33)) j++;
        if (j==e->image_count || e->images[j].user_id!=uid || e->images[j].item_id ||
            (!s->enhanced.images[j].item_id && (campus_media_ready(db,uid,(const char *)ref)
                || campus_media_available(db,(const char *)ref)))) {status=MCM_STATUS_FORBIDDEN;goto fail;}
        e->images[j].item_id=id;e->images[j].position=(uint8_t)i;
    }
    q=prepare(db,"INSERT INTO listing_history(item,version,city,category,body,declarations) SELECT id,?2,city,code,body,"
        "(SELECT group_concat(ref||'='||declaration) FROM media_asset JOIN media_declaration USING(ref) WHERE item=?1)"
        " FROM catalog LEFT JOIN item_category k ON k.item=id WHERE id=?1");
    if (!q) goto fail;
    sqlite3_bind_int64(q,1,id);sqlite3_bind_int64(q,2,version);
    if(finish(q)<0 || sqlite3_changes(db)!=1 || campus_media_sync(db,s,next)<0) goto fail;
    for (size_t i=0;i<e->image_count;i++) if(s->enhanced.images[i].item_id==id && !e->images[i].item_id) {
        q=prepare(db,"INSERT INTO archived_listing_media VALUES(?,?)");
        if(!q) goto fail;
        sqlite3_bind_text(q,1,e->images[i].ref,-1,SQLITE_STATIC);sqlite3_bind_int64(q,2,id);
        if(finish(q)<0) goto fail;
    }
    for(unsigned i=0;i<p[324];i++) {
        const char *labels[]={"","actual","illustration","ai"};
        q=prepare(db,"INSERT INTO media_declaration VALUES(?,?) ON CONFLICT(ref) DO UPDATE SET declaration=excluded.declaration WHERE declaration<>excluded.declaration");
        if(!q) goto fail;
        sqlite3_bind_text(q,1,(const char *)p+325+i*33,32,SQLITE_STATIC);
        sqlite3_bind_text(q,2,labels[wire[len-3+i]],-1,SQLITE_STATIC);
        if(finish(q)<0) goto fail;
        if(sqlite3_changes(db)) material=1;
    }
    if(material) for(size_t i=0;i<s->offer_count;i++) {
        const mcm_offer *o=&s->offers[i];
        if(o->item_id!=id || (o->state!=MCM_OFFER_PENDING && o->state!=MCM_OFFER_INQUIRY)) continue;
        if(e->price_versions[i]==UINT32_MAX) {status=MCM_STATUS_RESOURCE_LIMIT;goto fail;}
        e->price_versions[i]++;
        e->agreements[i]=MCM_DEAL_MANAGED;
    }
    e->revision++;e->has_deals=e->has_negotiation=1;
    if(save_core(db,next)<0 || save_item(db,next,item,wire[8])<0) goto fail;
    q=prepare(db,"UPDATE catalog SET city=? WHERE id=?");
    if(!q) goto fail;
    sqlite3_bind_int(q,1,wire[8]);sqlite3_bind_int64(q,2,id);
    if(finish(q)<0) goto fail;
    q=prepare(db,wire[9]?"INSERT OR REPLACE INTO item_category VALUES(?1,?2)":"DELETE FROM item_category WHERE item=?1");
    if(!q) goto fail;
    sqlite3_bind_int64(q,1,id);
    if(wire[9]) sqlite3_bind_int(q,2,wire[9]);
    if(finish(q)<0) goto fail;
    q=prepare(db,"INSERT OR REPLACE INTO listing_revision VALUES(?,?)");
    if(!q) goto fail;
    sqlite3_bind_int64(q,1,id);sqlite3_bind_int64(q,2,(sqlite3_int64)version+1);
    if(finish(q)<0 || run(db,"COMMIT")<0) goto fail;
    *s=*next;free(next);*n=336;return 0;
fail:
    run(db,"ROLLBACK");free(next);return status;
}
uint16_t campus_query(market_store *s,uint32_t user,const mcm_header *h,const uint8_t *p,
                      uint8_t *out,size_t cap,size_t *size) {
    if (!user && h->message_type!=MCM_MSG_DATABASE_ID && h->message_type!=MCM_MSG_MEDIA_COLLECT && h->message_type!=MCM_MSG_REPORT_COMMIT) return MCM_STATUS_UNAUTHORIZED;
    if (cap<MCM_MAX_FRAME_SIZE) return MCM_STATUS_INTERNAL_ERROR;
    sqlite3 *db=s->runtime->db;
    uint8_t body[MCM_MAX_PAYLOAD_SIZE]={0};
    uint8_t type=h->message_type;
    uint16_t status=0;
    size_t n=0;
    if (type==MCM_MSG_EDIT_ITEM) {
        status=edit_listing(s,user,p,h->payload_length,body,&n);
    } else if (type==MCM_MSG_PROFILE) {
        status=profile(s,user,p,h->payload_length,body,&n);
    } else if (type==MCM_MSG_DATABASE_ID) {
        if (h->payload_length) return MCM_STATUS_INVALID_MESSAGE;
        sqlite3_stmt *q=prepare(db,"SELECT instance FROM campus_meta WHERE id=1");
        if (sqlite3_step(q)!=SQLITE_ROW || sqlite3_column_bytes(q,0)!=16) status=MCM_STATUS_INTERNAL_ERROR;
        else { memcpy(body,sqlite3_column_blob(q,0),16); n=16; }
        sqlite3_finalize(q);
    } else if (type==MCM_MSG_RENTAL_READ || type==MCM_MSG_RENTAL_WRITE) {
        status=campus_rental(db,user,h,p,body,&n);
    } else if(type>=MCM_MSG_REPORT_COMMIT && type<=MCM_MSG_RETAKE_RECEIPT) {
        status=campus_checks(s,user,h,p,body,&n);
    } else if(type==MCM_MSG_MEDIA_COLLECT || type==MCM_MSG_MEDIA_VERIFIED) {
        status=campus_media_service(s,user,h,p,body,&n);
    } else if (type==MCM_MSG_ATTACHMENT_RECEIPT) {
        if(h->payload_length!=53 || p[52] || memchr(p+20,0,32)) return MCM_STATUS_INVALID_MESSAGE;
        sqlite3_stmt *q=prepare(db,"SELECT m.id,mm.ref FROM message m LEFT JOIN message_media mm ON mm.message=m.id "
                                   "WHERE m.thread=? AND m.sender=? AND m.nonce=?");
        if(!q) return MCM_STATUS_INTERNAL_ERROR;
        sqlite3_bind_int64(q,1,read32(p)); sqlite3_bind_int64(q,2,user); sqlite3_bind_blob(q,3,p+4,16,SQLITE_STATIC);
        int rc=sqlite3_step(q);
        if(rc==SQLITE_ROW){
            if(sqlite3_column_bytes(q,1)!=32 || memcmp(sqlite3_column_text(q,1),p+20,32)) status=MCM_STATUS_CONFLICT;
            else { put32(body,(uint32_t)sqlite3_column_int64(q,0)); n=4; }
        } else status=rc==SQLITE_DONE ? MCM_STATUS_NOT_FOUND : MCM_STATUS_INTERNAL_ERROR;
        sqlite3_finalize(q);
    } else if (type==MCM_MSG_MEDIA_ACCESS) {
        if (h->payload_length!=37 || p[32] || memchr(p,0,32)) return MCM_STATUS_INVALID_MESSAGE;
        status=campus_media_access(db,user,(const char *)p,read32(p+33));
    } else if ((type>=MCM_MSG_MOVE_PUBLISH && type<=MCM_MSG_MOVE_REMINDERS) ||
               type==MCM_MSG_MOVE_PRIVATE || type==MCM_MSG_MOVE_ORDER) {
        status=campus_move(s,user,h,p,body,&n);
    } else if (((type>=MCM_MSG_WANTED_PUBLISH && type<=MCM_MSG_WANTED_RECEIPT) || type==MCM_MSG_WANTED_NOTE || type==MCM_MSG_WANTED_NOTES)) {
        status=campus_wanted(s,user,h,p,body,&n);
    } else if (type>=MCM_MSG_INCIDENT_ACTION && type<=MCM_MSG_INCIDENT_LEGACY) {
        status=campus_incident(s,user,h,p,body,&n);
    } else if (type==MCM_MSG_SAFETY_LIST || type==MCM_MSG_SAFETY_FILE) {
        status=campus_safety(s,user,h,p,body,&n);
    } else if ((type>=MCM_MSG_WISH_CANCEL && type<=MCM_MSG_WISH_DECISION) || type==MCM_MSG_WISH_CARDS || type==MCM_MSG_WISH_CARD_SAVE) {
        status=campus_wishes(s,user,h,p,body,&n);
    } else if (type>=MCM_MSG_CONTACT && type<=MCM_MSG_STOCK_CHECK) {
        status=campus_contacts(s,user,h,p,body,&n);
    } else if (type==MCM_MSG_BADGE) {
        if (h->payload_length) return MCM_STATUS_INVALID_MESSAGE;
        put32(body,s->runtime->unread[user]); n=4;
    } else if (type==MCM_MSG_MEETING || type==MCM_MSG_MEETING_ACTION) {
        status=campus_meeting(s,user,h,p,body,&n);
    } else if (type==MCM_MSG_CASE || type==MCM_MSG_CASE_ACTION) {
        status=campus_case(s,user,h,p,body,&n);
    } else if (type==MCM_MSG_CATALOG) {
        int categorized=(h->payload_length==277);
        int extended=(h->payload_length==276 || categorized);
        if (categorized && p[276]>MCM_CATEGORY_MAX) return MCM_STATUS_INVALID_MESSAGE;
        if (extended && (read32(p+268) || read32(p+272)) &&
            (!read32(p+268) || read32(p+268)>=read32(p+272))) return MCM_STATUS_INVALID_MESSAGE;
        if ((!extended && h->payload_length!=268) || !memchr(p+12,0,256) || read32(p+8)>MCM_PRICE_MAX_CENTS)
            return MCM_STATUS_INVALID_MESSAGE;
        status=catalog_page(db,user,p,extended,categorized,body,&n);
        if (!status) { put32(body+n,s->runtime->unread[user]); n+=4; }
    } else if (type==MCM_MSG_ITEM_DETAIL || type==MCM_MSG_ORDER_TERMS) {
        int order=type==MCM_MSG_ORDER_TERMS;
        int with_version=!order && h->payload_length==7 && p[6]==1;
        int categorized=!order && (h->payload_length==6 || with_version) && p[4]==1 && p[5]==1;
        int stock_detail=categorized || (!order && h->payload_length==5 && p[4]==1);
        if (h->payload_length!=4 && !stock_detail) return MCM_STATUS_INVALID_MESSAGE;
        sqlite3_stmt *q=prepare(db,order?
            "SELECT t.city,t.body,t.thread,t.price FROM order_terms t JOIN conversation c ON c.id=t.thread WHERE t.id=? AND ? IN(c.seller,c.buyer)":
            "SELECT city,body,CASE WHEN seller=?2 THEN EXISTS(SELECT 1 FROM manual_unlist WHERE item=c.id) "
            "ELSE 0 END,k.code,(SELECT version FROM listing_revision WHERE item=c.id),EXISTS(SELECT 1 FROM resale_source WHERE item=c.id) FROM catalog c LEFT JOIN item_category k ON k.item=c.id WHERE c.id=?1");
        if (!q) return MCM_STATUS_INTERNAL_ERROR;
        sqlite3_bind_int64(q,1,read32(p));
        if (order || stock_detail) sqlite3_bind_int64(q,2,user);
        int rc=sqlite3_step(q);
        if (rc==SQLITE_ROW && sqlite3_column_bytes(q,1)==436) {
            body[0]=(uint8_t)sqlite3_column_int(q,0); memcpy(body+1,sqlite3_column_blob(q,1),436); n=437;
            if (!order) {
                uint32_t active=0;
                for (size_t i=s->offer_count;i>0;i--) {
                    const mcm_offer *o=&s->offers[i-1];
                    if (o->item_id==read32(p) && o->buyer_id==user &&
                        (o->state==MCM_OFFER_INQUIRY || o->state==MCM_OFFER_PENDING)) { active=o->offer_id; break; }
                }
                put32(body+n,active); n+=4;
                if (stock_detail) body[n++]=(uint8_t)sqlite3_column_int(q,2);
                if (categorized) body[n++]=(uint8_t)sqlite3_column_int(q,3);
                if (with_version) {
                    put32(body+n,(uint32_t)sqlite3_column_int64(q,4)); n+=4;
                    body[n++]=(uint8_t)sqlite3_column_int(q,5);
                }
            }
            if (order) { put32(body+n,(uint32_t)sqlite3_column_int64(q,2));put32(body+n+4,(uint32_t)sqlite3_column_int64(q,3));n+=8; }
        } else status=rc==SQLITE_DONE?MCM_STATUS_NOT_FOUND:MCM_STATUS_INTERNAL_ERROR;
        sqlite3_finalize(q);
    } else if (type==MCM_MSG_RECEIPT) {
        int categorized=h->payload_length==17 && p[16]==1;
        if (h->payload_length!=16 && !categorized) return MCM_STATUS_INVALID_MESSAGE;
        status=campus_replay(db,user,p,NULL,0,body); n=categorized ? 438 : 437;
    } else {
        int sending=type==MCM_MSG_SEND_TEXT || type==MCM_MSG_ATTACHMENT;
        int with_time=type==MCM_MSG_THREAD_TERMS && h->payload_length==9 && p[8]==1;
        uint8_t attachment[276]={0};
        if(type==MCM_MSG_ATTACHMENT){
            if(h->payload_length!=53 || p[52] || memchr(p+20,0,32)) return MCM_STATUS_INVALID_MESSAGE;
            memcpy(attachment,p,20);
            attachment[20]=1;
            memcpy(attachment+21,p+20,32);
            p=attachment;
        } else if ((!with_time && h->payload_length!=(sending?276u:8u)) || (sending && p[20]==1)) return MCM_STATUS_INVALID_MESSAGE;
        mcm_header query=*h;
        query.message_type=MCM_MSG_THREAD_TERMS; query.payload_length=8;
        uint8_t id_cursor[8]={0}; memcpy(id_cursor,p,4);
        /* Shared participant/state checks run before any private row is accessed. */
        status=deal_dispatch(s,user,&query,id_cursor,out,cap,size);
        if (status) return status;
        memcpy(body,out+MCM_HEADER_SIZE,32);
        if (sending) {
            uint32_t state=read32(body+28);
            int writable=body[21]==MCM_OFFER_INQUIRY || body[21]==MCM_OFFER_PENDING ||
                         state==MCM_TRADE_RESERVED || state==MCM_TRADE_COMPLETED;
            status=append_message(db,user,p,writable,body); n=4;
        } else {
            n=type==MCM_MSG_THREAD?24:32;
            status=messages(db,read32(p),read32(p+4),with_time,body,&n);
        }
    }
    if (status) return status;
    mcm_header reply=*h; reply.flags=MCM_FLAGS_SUCCESS; reply.payload_length=(uint32_t)n;
    if (mcm_encode_header(&reply,out,cap)!=MCM_CODEC_OK) return MCM_STATUS_INTERNAL_ERROR;
    memcpy(out+MCM_HEADER_SIZE,body,n); *size=MCM_HEADER_SIZE+n; return 0;
}

uint16_t campus_login(market_store *s,session_store *sessions,server_session *session,const mcm_login_request *r) {
    if (session->session_id) return MCM_STATUS_ALREADY_AUTHENTICATED;
    sqlite3 *db=s->runtime->db;
    uint8_t digest[32];
#ifdef __APPLE__
    CC_SHA256(r->password,(CC_LONG)strlen(r->password),digest);
#else
    SHA256((const unsigned char *)r->password,strlen(r->password),digest);
#endif
    if (run(db,"BEGIN IMMEDIATE")<0) return MCM_STATUS_INTERNAL_ERROR;
    sqlite3_stmt *q=prepare(db,"SELECT t.email,t.purpose,i.uid FROM ticket t LEFT JOIN identity i ON i.email=t.email WHERE t.digest=? AND t.name=? AND t.expires>unixepoch()");
    sqlite3_bind_blob(q,1,digest,32,SQLITE_STATIC); sqlite3_bind_text(q,2,r->student_id,-1,SQLITE_STATIC);
    int rc=sqlite3_step(q);
    uint16_t status=MCM_STATUS_INVALID_CREDENTIALS;
    market_store *next=NULL;
    uint32_t uid=0;
    char email[128]={0};
    if (rc!=SQLITE_ROW || sqlite3_column_bytes(q,0)>=(int)sizeof email) {
        sqlite3_finalize(q); goto fail;
    }
    memcpy(email,sqlite3_column_text(q,0),(size_t)sqlite3_column_bytes(q,0));
    int registration=!strcmp((const char *)sqlite3_column_text(q,1),"register");
    uid=(uint32_t)sqlite3_column_int64(q,2); sqlite3_finalize(q);
    if (registration) {
        if (uid) goto fail;
        next=malloc(sizeof *next);
        if (!next) { status=MCM_STATUS_INTERNAL_ERROR; goto fail; }
        *next=*s;
        status=account_create_student(next,r->student_id,&uid);
        if (status) goto fail;
        status=MCM_STATUS_INTERNAL_ERROR;
        q=prepare(db,"INSERT INTO identity VALUES(?,?,?)");
        sqlite3_bind_text(q,1,email,-1,SQLITE_STATIC); sqlite3_bind_text(q,2,r->student_id,-1,SQLITE_STATIC); sqlite3_bind_int64(q,3,uid);
        if (finish(q)<0 || save_core(db,next)<0) goto fail;
        /* Claim only the verifier attached to this exact registration ticket.
           Old, passwordless fixtures stay readable. Both writes roll back together. */
        q=prepare(db,"INSERT INTO student_password SELECT ?,salt,verifier FROM pending_password WHERE digest=?");
        if (!q) goto fail;
        sqlite3_bind_text(q,1,email,-1,SQLITE_STATIC);
        sqlite3_bind_blob(q,2,digest,32,SQLITE_STATIC);
        if (finish(q)<0) goto fail;
    } else if (!uid) goto fail;
    q=prepare(db,"DELETE FROM ticket WHERE digest=?");
    sqlite3_bind_blob(q,1,digest,32,SQLITE_STATIC);
    if (finish(q)<0) { status=MCM_STATUS_INTERNAL_ERROR; goto fail; }
    status=session_claim_campus(sessions,session,uid);
    if (status) goto fail;
    if (run(db,"COMMIT")<0) { session_release(sessions,session); status=MCM_STATUS_INTERNAL_ERROR; goto fail; }
    if (next) *s=*next;
    free(next); return 0;
fail:
    run(db,"ROLLBACK"); free(next); return status;
}
