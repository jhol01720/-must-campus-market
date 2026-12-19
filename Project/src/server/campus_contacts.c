#include "campus_contacts.h"
#include "campus_move.h"
#include "campus_move_deals.h"
#include "enhanced.h"
#include <stdlib.h>
#include <string.h>

static uint32_t number(const uint8_t *p) {
    return (uint32_t)p[0]<<24 | (uint32_t)p[1]<<16 | (uint32_t)p[2]<<8 | p[3];
}
static void put32(uint8_t *p,uint32_t x) {
    p[0]=(uint8_t)(x>>24); p[1]=(uint8_t)(x>>16); p[2]=(uint8_t)(x>>8); p[3]=(uint8_t)x;
}
static sqlite3_stmt *prepare(sqlite3 *db,const char *sql) {
    sqlite3_stmt *q=NULL;
    if (sqlite3_prepare_v2(db,sql,-1,&q,NULL)!=SQLITE_OK) return NULL;
    return q;
}
static int finish(sqlite3_stmt *q) {
    int rc=sqlite3_step(q);
    sqlite3_finalize(q);
    return rc==SQLITE_DONE ? 0 : -1;
}
static int run(sqlite3 *db,const char *sql) {
    return sqlite3_exec(db,sql,NULL,NULL,NULL)==SQLITE_OK ? 0 : -1;
}
static sqlite3_stmt *pair(sqlite3 *db,const char *sql,uint32_t a,uint32_t b) {
    sqlite3_stmt *q=prepare(db,sql);
    if (q) { sqlite3_bind_int64(q,1,a); sqlite3_bind_int64(q,2,b); }
    return q;
}
int campus_contacts_schema(sqlite3 *db) {
    return run(db,
        "CREATE TABLE IF NOT EXISTS contact_block(actor INTEGER,other INTEGER,PRIMARY KEY(actor,other));"
        "CREATE TABLE IF NOT EXISTS contact_delivery(id INTEGER PRIMARY KEY,sender INTEGER,recipient INTEGER,at INTEGER);"
        "CREATE INDEX IF NOT EXISTS contact_recent ON contact_delivery(sender,recipient,at);"
        "CREATE TABLE IF NOT EXISTS contact_cooldown(sender INTEGER,recipient INTEGER,until_at INTEGER,PRIMARY KEY(sender,recipient));"
        "CREATE TABLE IF NOT EXISTS contact_policy(id INTEGER PRIMARY KEY CHECK(id=1),window_seconds INTEGER CHECK(window_seconds>0),"
        "max_messages INTEGER CHECK(max_messages>0),cooldown_seconds INTEGER CHECK(cooldown_seconds>0));"
        "INSERT OR IGNORE INTO contact_policy VALUES(1,60,12,60);"
        "CREATE TABLE IF NOT EXISTS contact_rule_version(version INTEGER NOT NULL);"
        "INSERT INTO contact_rule_version SELECT 1 WHERE NOT EXISTS(SELECT 1 FROM contact_rule_version);"
        "CREATE TABLE IF NOT EXISTS contact_phrase(phrase TEXT PRIMARY KEY,enabled INTEGER NOT NULL);"
        "CREATE TRIGGER IF NOT EXISTS contact_phrase_create AFTER INSERT ON contact_phrase BEGIN UPDATE contact_rule_version SET version=version+1; END;"
        "CREATE TRIGGER IF NOT EXISTS contact_phrase_edit AFTER UPDATE ON contact_phrase BEGIN UPDATE contact_rule_version SET version=version+1; END;"
        "CREATE TRIGGER IF NOT EXISTS contact_phrase_remove AFTER DELETE ON contact_phrase BEGIN UPDATE contact_rule_version SET version=version+1; END;"
        "INSERT OR IGNORE INTO contact_phrase VALUES('you are trash',1),('你是个废物',1),('你是個廢物',1),('你去死吧',1),('你去死吧！',1);"
        "CREATE TABLE IF NOT EXISTS contact_receipt(actor INTEGER,nonce BLOB,kind INTEGER,input BLOB,result BLOB,PRIMARY KEY(actor,nonce));"
        "CREATE TABLE IF NOT EXISTS offer_promise(offer INTEGER PRIMARY KEY REFERENCES conversation(id),"
        "returns INTEGER NOT NULL,spec BLOB NOT NULL,defects BLOB NOT NULL);"
        "CREATE TABLE IF NOT EXISTS order_promise(trade INTEGER PRIMARY KEY REFERENCES order_terms(id),"
        "version INTEGER NOT NULL,returns INTEGER NOT NULL,spec BLOB NOT NULL,defects BLOB NOT NULL,completed_at INTEGER);");
}
int campus_contact_set_block(sqlite3 *db,uint32_t actor,uint32_t other,int blocked) {
    return finish(pair(db,blocked ? "INSERT OR IGNORE INTO contact_block VALUES(?,?)" :
                           "DELETE FROM contact_block WHERE actor=? AND other=?",actor,other));
}
static uint16_t contact_state(sqlite3 *db,uint32_t actor,uint32_t other,uint8_t *out) {
    sqlite3_stmt *q=pair(db,"SELECT EXISTS(SELECT 1 FROM contact_block WHERE actor=?1 AND other=?2),"
        "EXISTS(SELECT 1 FROM contact_block WHERE actor=?2 AND other=?1),"
        "coalesce((SELECT until_at FROM contact_cooldown WHERE sender=?1 AND recipient=?2),0)",actor,other);
    if (sqlite3_step(q)!=SQLITE_ROW) { sqlite3_finalize(q); return MCM_STATUS_INTERNAL_ERROR; }
    out[0]=(uint8_t)sqlite3_column_int(q,0); out[1]=(uint8_t)sqlite3_column_int(q,1);
    sqlite3_int64 remaining=sqlite3_column_int64(q,2)-move_now();
    put32(out+2,remaining>0?(uint32_t)remaining:0);
    sqlite3_finalize(q); return 0;
}
uint16_t campus_contact_new_thread(sqlite3 *db,uint32_t actor,uint32_t seller) {
    uint8_t state[6];
    uint16_t status=contact_state(db,actor,seller,state);
    if (status) return status;
    return state[0] || state[1] ? MCM_STATUS_CONTACT_BLOCKED : 0;
}

/* All input has passed the canonical UTF-8 text codec. Fold the fullwidth
 * ASCII block and spaces before exact matching. Quoted safety discussions
 * stay outside the small set of high-confidence direct insults. */
static void normalize_phrase(const uint8_t *src,char out[256]) {
    size_t n=0;
    while (*src) {
        unsigned c=*src++;
        if (c==0xef && src[0]>=0xbc && src[0]<=0xbd && src[1]>=0x80 && src[1]<=0xbf) {
            unsigned cp=0xf000u + ((src[0]&63u)<<6) + (src[1]&63u);
            if (cp>=0xff01 && cp<=0xff5e) { c=cp-0xfee0; src+=2; }
        } else if (c==0xe3 && src[0]==0x80 && src[1]==0x80) { c=' '; src+=2; }
        if (c==' ' && (n==0 || out[n-1]==' ')) continue;
        out[n++]=(char)((c>='A' && c<='Z') ? c+32 : c);
    }
    while (n && strchr(" !?.",out[n-1])) --n;
    out[n]=0;
}
uint16_t campus_contact_delivery(sqlite3 *db,uint32_t sender,uint32_t other,const uint8_t *text) {
    uint8_t state[6];
    uint16_t status=contact_state(db,sender,other,state);
    if (status) return status;
    if (state[0] || state[1]) return MCM_STATUS_CONTACT_BLOCKED;
    if (number(state+2)) return MCM_STATUS_CONTACT_COOLDOWN;
    if (text) {
        char normalized[256];
        normalize_phrase(text,normalized);
        sqlite3_stmt *rule=prepare(db,"SELECT 1 FROM contact_phrase WHERE enabled AND "
            "replace(replace(phrase,'個','个'),'廢','废')=replace(replace(?1,'個','个'),'廢','废') LIMIT 1");
        sqlite3_bind_text(rule,1,normalized,-1,SQLITE_STATIC);
        int rc=sqlite3_step(rule); sqlite3_finalize(rule);
        if (rc==SQLITE_ROW) return MCM_STATUS_REWRITE;
        if (rc!=SQLITE_DONE) return MCM_STATUS_INTERNAL_ERROR;
    }
    uint32_t now=move_now();
    sqlite3_stmt *q=pair(db,"SELECT (SELECT count(*) FROM contact_delivery WHERE sender=?1 AND recipient=?2 "
        "AND at>?3-window_seconds)>=max_messages,cooldown_seconds FROM contact_policy WHERE id=1",sender,other);
    sqlite3_bind_int64(q,3,now);
    if (sqlite3_step(q)!=SQLITE_ROW) { sqlite3_finalize(q); return MCM_STATUS_INTERNAL_ERROR; }
    int limited=sqlite3_column_int(q,0);
    sqlite3_int64 until=(sqlite3_int64)now+sqlite3_column_int64(q,1);
    sqlite3_finalize(q);
    if (limited) {
        q=pair(db,"INSERT OR REPLACE INTO contact_cooldown VALUES(?,?,?)",sender,other);
        sqlite3_bind_int64(q,3,until);
        if (finish(q)<0) return MCM_STATUS_INTERNAL_ERROR;
        /* Starting the cooldown closes this run. */
        return finish(pair(db,"DELETE FROM contact_delivery WHERE sender=? AND recipient=?",sender,other))<0 ?
               MCM_STATUS_INTERNAL_ERROR : MCM_STATUS_CONTACT_COOLDOWN;
    }
    q=pair(db,"DELETE FROM contact_delivery WHERE (sender=?2 AND recipient=?1) OR "
        "(sender=?1 AND recipient=?2 AND at<=?3-(SELECT window_seconds FROM contact_policy WHERE id=1))",sender,other);
    sqlite3_bind_int64(q,3,now);
    if (finish(q)<0 || finish(pair(db,"DELETE FROM contact_cooldown WHERE sender=? AND recipient=?",other,sender))<0)
        return MCM_STATUS_INTERNAL_ERROR;
    q=pair(db,"INSERT INTO contact_delivery(sender,recipient,at) VALUES(?,?,?)",sender,other);
    sqlite3_bind_int64(q,3,now);
    return finish(q)<0 ? MCM_STATUS_INTERNAL_ERROR : 0;
}

static size_t slot(const market_store *s,uint32_t offer) {
    size_t i=0;
    while (i<s->offer_count && s->offers[i].offer_id!=offer) ++i;
    return i;
}
int campus_freeze_agreement(sqlite3 *db,const market_store *s,const mcm_trade *t) {
    size_t i=slot(s,t->offer_id);
    if (i==s->offer_count) return -1;
    sqlite3_stmt *q=prepare(db,"INSERT INTO order_promise(trade,version,returns,spec,defects) "
        "SELECT ?1,?2,coalesce(p.returns,0),coalesce(p.spec,zeroblob(256)),coalesce(p.defects,zeroblob(256)) "
        "FROM conversation c LEFT JOIN offer_promise p ON p.offer=c.id WHERE c.id=?3");
    sqlite3_bind_int64(q,1,t->trade_id); sqlite3_bind_int64(q,2,s->enhanced.price_versions[i]);
    sqlite3_bind_int64(q,3,t->offer_id);
    return finish(q)<0 || sqlite3_changes(db)!=1 ? -1 : 0;
}
int campus_handoff_time(sqlite3 *db,uint32_t trade) {
    return finish(pair(db,"UPDATE order_promise SET completed_at=?1 WHERE trade=?2 AND completed_at IS NULL",move_now(),trade));
}
int campus_return_route(sqlite3 *db,uint32_t trade) {
    sqlite3_stmt *q=pair(db,"SELECT EXISTS(SELECT 1 FROM order_promise WHERE trade=?1 AND returns=1 "
        "AND ?2>=completed_at AND ?2<completed_at+86400)",trade,move_now());
    int result=sqlite3_step(q)==SQLITE_ROW ? (sqlite3_column_int(q,0)?1:2) : -1;
    sqlite3_finalize(q); return result;
}

/* Flags for presence and return policy, shared negotiation version, completion
 * timestamp and two fixed UTF-8 fields. Presence zero identifies a legacy order. */
static uint16_t promise(sqlite3 *db,int order,uint32_t id,uint32_t version,uint8_t *out,size_t *n) {
    sqlite3_stmt *q=prepare(db,order ?
        "SELECT returns,spec,defects,version,completed_at FROM order_promise WHERE trade=?" :
        "SELECT returns,spec,defects,NULL,NULL FROM offer_promise WHERE offer=?");
    sqlite3_bind_int64(q,1,id);
    int rc=sqlite3_step(q);
    *n=526;
    memset(out,0,*n);
    out[0]=(!order || rc==SQLITE_ROW);
    if (rc==SQLITE_ROW) {
        if (sqlite3_column_bytes(q,1)!=256 || sqlite3_column_bytes(q,2)!=256) {
            sqlite3_finalize(q); return MCM_STATUS_INTERNAL_ERROR;
        }
        out[5]=(uint8_t)sqlite3_column_int(q,0);
        memcpy(out+14,sqlite3_column_blob(q,1),256); memcpy(out+270,sqlite3_column_blob(q,2),256);
        if (order) version=(uint32_t)sqlite3_column_int64(q,3);
        put32(out+10,(uint32_t)sqlite3_column_int64(q,4));
    }
    sqlite3_finalize(q);
    put32(out+1,version);
    return (rc==SQLITE_ROW || rc==SQLITE_DONE) ? 0 : MCM_STATUS_INTERNAL_ERROR;
}
static uint16_t edit_promise(market_store *s,size_t i,const uint8_t *p,uint8_t *out,size_t *n,market_store **candidate) {
    const mcm_offer *o=&s->offers[i];
    if (o->state!=MCM_OFFER_INQUIRY && o->state!=MCM_OFFER_PENDING) return MCM_STATUS_INVALID_STATE;
    uint32_t version=s->enhanced.price_versions[i];
    if (number(p+4)!=version) return MCM_STATUS_CONFLICT;
    sqlite3 *db=s->runtime->db;
    uint16_t status=campus_move_check_open(db,o->item_id);
    if (status) return status;
    status=promise(db,0,o->offer_id,version,out,n);
    if (status || (out[5]==p[8] && !memcmp(out+14,p+9,512))) return status;
    if (version==UINT32_MAX) return MCM_STATUS_RESOURCE_LIMIT;
    market_store *next=malloc(sizeof *next);
    if (!next) return MCM_STATUS_INTERNAL_ERROR;
    *candidate=next; *next=*s;
    next->enhanced.price_versions[i]=version+1;
    next->enhanced.agreements[i]=MCM_DEAL_MANAGED;
    next->enhanced.has_deals=next->enhanced.has_negotiation=1;
    next->enhanced.revision++;
    sqlite3_stmt *q=prepare(db,"INSERT OR REPLACE INTO offer_promise VALUES(?,?,?,?)");
    sqlite3_bind_int64(q,1,o->offer_id); sqlite3_bind_int(q,2,p[8]);
    sqlite3_bind_blob(q,3,p+9,256,SQLITE_STATIC); sqlite3_bind_blob(q,4,p+265,256,SQLITE_STATIC);
    if (finish(q)<0 || campus_stage_core(s,next,0)<0) return MCM_STATUS_INTERNAL_ERROR;
    return promise(db,0,o->offer_id,version+1,out,n);
}
static int valid_field(const uint8_t *b) {
    const uint8_t empty[256]={0};
    return !memcmp(b,empty,256) || mcm_nonblank_single_line(b,256);
}
uint16_t campus_contacts(market_store *s,uint32_t user,const mcm_header *h,const uint8_t *p,uint8_t *out,size_t *n) {
    uint8_t kind=h->message_type;
    int edit=kind==MCM_MSG_PROMISE_EDIT, block=kind==MCM_MSG_CONTACT_BLOCK, order=kind==MCM_MSG_ORDER_PROMISE;
    if (h->payload_length!=(edit?537u:block?21u:4u)) return MCM_STATUS_INVALID_MESSAGE;
    const uint8_t zero[16]={0}, *nonce=edit?p:p+4;
    uint32_t id=number(edit?p+16:p);
    if (!id || ((edit||block) && !memcmp(nonce,zero,16))) return MCM_STATUS_INVALID_MESSAGE;
    if ((block && p[20]>1) || (edit && (p[24]>1 || !valid_field(p+25) || !valid_field(p+281)))) return MCM_STATUS_INVALID_MESSAGE;
    sqlite3 *db=s->runtime->db;
    sqlite3_stmt *q=prepare(db,order ?
        "SELECT c.id,c.seller,c.buyer FROM order_terms t JOIN conversation c ON c.id=t.thread WHERE t.id=?" :
        "SELECT id,seller,buyer FROM conversation WHERE id=?");
    sqlite3_bind_int64(q,1,id);
    int rc=sqlite3_step(q);
    uint32_t offer=(uint32_t)sqlite3_column_int64(q,0),seller=(uint32_t)sqlite3_column_int64(q,1),buyer=(uint32_t)sqlite3_column_int64(q,2);
    sqlite3_finalize(q);
    if (rc!=SQLITE_ROW) return rc==SQLITE_DONE ? MCM_STATUS_NOT_FOUND : MCM_STATUS_INTERNAL_ERROR;
    if (user!=seller && user!=buyer) return MCM_STATUS_NOT_FOUND;
    uint32_t other=user==seller?buyer:seller;
    size_t i=slot(s,offer);
    if (i==s->offer_count) return MCM_STATUS_INTERNAL_ERROR;
    if (kind==MCM_MSG_STOCK_CHECK) {
        const mcm_offer *o=&s->offers[i];
        for (size_t j=0;j<s->item_count;j++) {
            if (s->items[j].item_id!=o->item_id) continue;
            out[0]=s->items[j].state;
            put32(out+1,s->enhanced.price_versions[i]); put32(out+5,o->trade_id);
            put32(out+9,1); *n=13; return 0;
        }
        return MCM_STATUS_INTERNAL_ERROR;
    }
    if (kind==MCM_MSG_CONTACT) { *n=6; return contact_state(db,user,other,out); }
    if (!edit && !block) return promise(db,order,id,s->enhanced.price_versions[i],out,n);
    if (run(db,"BEGIN IMMEDIATE")<0) return MCM_STATUS_INTERNAL_ERROR;
    uint16_t status=MCM_STATUS_INTERNAL_ERROR;
    market_store *next=NULL;
    q=prepare(db,"SELECT kind,input,result FROM contact_receipt WHERE actor=? AND nonce=?");
    sqlite3_bind_int64(q,1,user); sqlite3_bind_blob(q,2,nonce,16,SQLITE_STATIC);
    rc=sqlite3_step(q);
    if (rc==SQLITE_ROW) {
        int len=sqlite3_column_bytes(q,2);
        if (sqlite3_column_int(q,0)!=kind || sqlite3_column_bytes(q,1)!=(int)h->payload_length ||
            memcmp(p,sqlite3_column_blob(q,1),h->payload_length)) status=MCM_STATUS_CONFLICT;
        else if (len==(edit?526:6)) { memcpy(out,sqlite3_column_blob(q,2),(size_t)len); *n=(size_t)len; status=0; }
        sqlite3_finalize(q); goto rollback;
    }
    sqlite3_finalize(q);
    if (rc!=SQLITE_DONE) goto rollback;
    if (block) {
        if (campus_contact_set_block(db,user,other,p[20])<0) goto rollback;
        *n=6; status=contact_state(db,user,other,out);
    } else status=edit_promise(s,i,p+16,out,n,&next);
    if (status) goto rollback;
    q=prepare(db,"INSERT INTO contact_receipt VALUES(?,?,?,?,?)");
    sqlite3_bind_int64(q,1,user); sqlite3_bind_blob(q,2,nonce,16,SQLITE_STATIC);
    sqlite3_bind_int(q,3,kind); sqlite3_bind_blob(q,4,p,(int)h->payload_length,SQLITE_STATIC);
    sqlite3_bind_blob(q,5,out,(int)*n,SQLITE_STATIC);
    if (finish(q)<0 || run(db,"COMMIT")<0) { status=MCM_STATUS_INTERNAL_ERROR; goto rollback; }
    if (next) *s=*next;
    free(next); return 0;
rollback:
    run(db,"ROLLBACK"); free(next); return status;
}
