#include "campus_db.h"
#include "enhanced.h"
#include <stdlib.h>
#include <string.h>

enum { KEEP=1, CANCEL=2, PROMPT_SIZE=140, PROMPT_LIMIT=20 };
_Static_assert(PROMPT_SIZE * PROMPT_LIMIT <= MCM_MAX_PAYLOAD_SIZE, "prompt page capacity");

int campus_wishes_schema(sqlite3 *db) {
    const char *sql=
        "CREATE TABLE IF NOT EXISTS cancelled_wish(rule INTEGER PRIMARY KEY,owner INTEGER NOT NULL);"
        "CREATE TABLE IF NOT EXISTS wish_prompt("
        "id INTEGER PRIMARY KEY,trade INTEGER NOT NULL REFERENCES order_terms(id),rule INTEGER NOT NULL,"
        "owner INTEGER NOT NULL,item INTEGER NOT NULL REFERENCES catalog(id),keywords TEXT NOT NULL,"
        "decision INTEGER NOT NULL DEFAULT 0 CHECK(decision IN(0,1,2)),UNIQUE(trade,rule));"
        "CREATE TABLE IF NOT EXISTS wish_card(rule INTEGER PRIMARY KEY,city INTEGER NOT NULL,note TEXT NOT NULL,done INTEGER NOT NULL,post INTEGER);"
        "CREATE TABLE IF NOT EXISTS wish_description(rule INTEGER PRIMARY KEY,owner INTEGER NOT NULL,text TEXT NOT NULL);"
        "CREATE TABLE IF NOT EXISTS wish_card_save(owner INTEGER NOT NULL,nonce BLOB NOT NULL,body BLOB NOT NULL,rule INTEGER NOT NULL,PRIMARY KEY(owner,nonce));"
        "CREATE INDEX IF NOT EXISTS pending_wishes ON wish_prompt(owner,id) WHERE decision=0;";
    return sqlite3_exec(db,sql,NULL,NULL,NULL)==SQLITE_OK ? 0 : -1;
}

static uint32_t read32(const uint8_t *p) {
    return (uint32_t)p[0]<<24 | (uint32_t)p[1]<<16 | (uint32_t)p[2]<<8 | p[3];
}

static void put32(uint8_t *p,uint32_t v) {
    p[0]=(uint8_t)(v>>24); p[1]=(uint8_t)(v>>16); p[2]=(uint8_t)(v>>8); p[3]=(uint8_t)v;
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

/* Run only on the transition to completed, in the transaction saving that trade. */
int campus_stage_wish_prompts(sqlite3 *db,const market_store *s,const mcm_trade *trade) {
    size_t i=0;
    while (i<s->item_count && s->items[i].item_id!=trade->item_id) i++;
    if (i==s->item_count) return -1;
    const mcm_item *item=&s->items[i];
    for (size_t j=0;j<s->enhanced.wish_count;j++) {
        const mcm_wish *w=&s->enhanced.wishes[j];
        if (w->user_id!=trade->buyer_id) continue;
        sqlite3_stmt *q=prepare(db,
            "INSERT INTO wish_prompt(trade,rule,owner,item,keywords) SELECT ?1,?2,?3,?4,?5 "
            "WHERE ?6 OR EXISTS(SELECT 1 FROM wanted_post p JOIN wanted_response r ON r.post=p.id "
            "WHERE p.owner=?3 AND p.rule=?2 AND r.item=?4)");
        if (!q) return -1;
        sqlite3_bind_int64(q,1,trade->trade_id);
        sqlite3_bind_int64(q,2,w->rule_id);
        sqlite3_bind_int64(q,3,w->user_id);
        sqlite3_bind_int64(q,4,item->item_id);
        sqlite3_bind_text(q,5,w->keywords,-1,SQLITE_STATIC);
        sqlite3_bind_int(q,6,wish_matches_item(w,item,trade->price_cents));
        if (finish(q)) return -1;
    }
    return 0;
}

static uint16_t list_prompts(sqlite3 *db,uint32_t user,uint8_t *out,size_t *size) {
    sqlite3_stmt *q=prepare(db,"SELECT p.trade,p.rule,p.item,c.title,p.keywords FROM wish_prompt p "
                            "JOIN catalog c ON c.id=p.item WHERE p.owner=? AND p.decision=0 ORDER BY p.id LIMIT ?");
    if (!q) return MCM_STATUS_INTERNAL_ERROR;
    sqlite3_bind_int64(q,1,user);
    sqlite3_bind_int(q,2,PROMPT_LIMIT);
    int rc;
    while ((rc=sqlite3_step(q))==SQLITE_ROW) {
        uint8_t *record=out+*size;
        for (int k=0;k<3;k++) put32(record+4*k,(uint32_t)sqlite3_column_int64(q,k));
        for (int k=0;k<2;k++) {
            const unsigned char *value=sqlite3_column_text(q,3+k);
            int length=sqlite3_column_bytes(q,3+k);
            if (!value || length<1 || length>=64) {
                sqlite3_finalize(q);
                return MCM_STATUS_INTERNAL_ERROR;
            }
            memcpy(record+12+64*k,value,(size_t)length);
        }
        *size+=PROMPT_SIZE;
    }
    sqlite3_finalize(q);
    return rc==SQLITE_DONE ? 0 : MCM_STATUS_INTERNAL_ERROR;
}

static void remove_rule(mcm_enhanced *e,size_t index) {
    uint32_t rule=e->wishes[index].rule_id;
    memmove(e->wishes+index,e->wishes+index+1,(e->wish_count-index-1)*sizeof *e->wishes);
    e->wish_count--;
    size_t kept=0;
    for (size_t i=0;i<e->notice_count;i++) {
        mcm_notice *notice=&e->notices[i];
        for (size_t j=0;j<notice->count;j++) {
            if (notice->rules[j]!=rule) continue;
            memmove(notice->rules+j,notice->rules+j+1,(notice->count-j-1)*sizeof *notice->rules);
            notice->rules[--notice->count]=0;
            break;
        }
        if (notice->count) {
            if (kept!=i) e->notices[kept]=*notice;
            kept++;
        }
    }
    e->notice_count=kept;
    e->revision++;
}

static uint16_t cancel_wish(market_store *s,uint32_t user,uint32_t rule,market_store **candidate) {
    sqlite3 *db=s->runtime->db;
    size_t i=0;
    while (i<s->enhanced.wish_count && s->enhanced.wishes[i].rule_id!=rule) i++;
    if (i==s->enhanced.wish_count) {
        sqlite3_stmt *q=prepare(db,"SELECT 1 FROM cancelled_wish WHERE rule=? AND owner=?");
        if (!q) return MCM_STATUS_INTERNAL_ERROR;
        sqlite3_bind_int64(q,1,rule);
        sqlite3_bind_int64(q,2,user);
        int rc=sqlite3_step(q);
        sqlite3_finalize(q);
        if (rc==SQLITE_ROW) return 0;
        return rc==SQLITE_DONE ? MCM_STATUS_NOT_FOUND : MCM_STATUS_INTERNAL_ERROR;
    }
    if (s->enhanced.wishes[i].user_id!=user) return MCM_STATUS_FORBIDDEN;
    sqlite3_stmt *q=prepare(db,"INSERT INTO cancelled_wish(rule,owner) VALUES(?,?)");
    if (!q) return MCM_STATUS_INTERNAL_ERROR;
    sqlite3_bind_int64(q,1,rule);
    sqlite3_bind_int64(q,2,user);
    if (finish(q)) return MCM_STATUS_INTERNAL_ERROR;
    q=prepare(db,"UPDATE wish_prompt SET decision=? WHERE rule=? AND owner=? AND decision=0");
    if (!q) return MCM_STATUS_INTERNAL_ERROR;
    sqlite3_bind_int(q,1,CANCEL);
    sqlite3_bind_int64(q,2,rule);
    sqlite3_bind_int64(q,3,user);
    if (finish(q)) return MCM_STATUS_INTERNAL_ERROR;
    *candidate=malloc(sizeof **candidate);
    if (!*candidate) return MCM_STATUS_INTERNAL_ERROR;
    **candidate=*s;
    remove_rule(&(*candidate)->enhanced,i);
    return campus_stage_core(s,*candidate,0)==0 ? 0 : MCM_STATUS_INTERNAL_ERROR;
}

static uint16_t decide(market_store *s,uint32_t user,const uint8_t *p,market_store **candidate) {
    sqlite3 *db=s->runtime->db;
    uint32_t trade=read32(p),rule=read32(p+4);
    sqlite3_stmt *q=prepare(db,"SELECT decision FROM wish_prompt WHERE trade=? AND rule=? AND owner=?");
    if (!q) return MCM_STATUS_INTERNAL_ERROR;
    sqlite3_bind_int64(q,1,trade);
    sqlite3_bind_int64(q,2,rule);
    sqlite3_bind_int64(q,3,user);
    int rc=sqlite3_step(q);
    int prior=rc==SQLITE_ROW ? sqlite3_column_int(q,0) : 0;
    sqlite3_finalize(q);
    if (rc!=SQLITE_ROW) return rc==SQLITE_DONE ? MCM_STATUS_NOT_FOUND : MCM_STATUS_INTERNAL_ERROR;
    if (prior) return prior==p[8] ? 0 : MCM_STATUS_CONFLICT;
    if (p[8]==CANCEL) return cancel_wish(s,user,rule,candidate);
    q=prepare(db,"UPDATE wish_prompt SET decision=? WHERE trade=? AND rule=? AND owner=?");
    if (!q) return MCM_STATUS_INTERNAL_ERROR;
    sqlite3_bind_int(q,1,KEEP);
    sqlite3_bind_int64(q,2,trade);
    sqlite3_bind_int64(q,3,rule);
    sqlite3_bind_int64(q,4,user);
    return finish(q);
}

/* Private fields travel only in the owner's book. A public post keeps its own budget. */
enum { CARD_READ_SIZE=148, CARD_WRITE_SIZE=163 };
_Static_assert(16*CARD_READ_SIZE <= MCM_MAX_PAYLOAD_SIZE, "owner wish book fits one frame");
static uint16_t card_book(market_store *s,uint32_t owner,uint8_t *out,size_t *size) {
    sqlite3_stmt *q=prepare(s->runtime->db,
        "SELECT c.city,c.note,c.done,COALESCE(c.post,(SELECT MAX(id) FROM wanted_post WHERE owner=?2 AND rule=?1 AND status<>2)) "
        "FROM (SELECT 1) LEFT JOIN wish_card c ON c.rule=?1");
    if (!q) return MCM_STATUS_INTERNAL_ERROR;
    uint16_t status=0;
    for (size_t i=0;i<s->enhanced.wish_count;i++) {
        const mcm_wish *w=&s->enhanced.wishes[i];
        if (w->user_id!=owner) continue;
        sqlite3_reset(q); sqlite3_bind_int64(q,1,w->rule_id); sqlite3_bind_int64(q,2,owner);
        if (sqlite3_step(q)!=SQLITE_ROW || *size+CARD_READ_SIZE>MCM_MAX_PAYLOAD_SIZE) {status=MCM_STATUS_INTERNAL_ERROR;break;}
        uint8_t *row=out+*size;
        memset(row,0,CARD_READ_SIZE);
        put32(row,w->rule_id); put32(row+4,(uint32_t)sqlite3_column_int64(q,3)); put32(row+8,w->max_price);
        row[12]=(uint8_t)sqlite3_column_int(q,0);row[13]=(uint8_t)sqlite3_column_int(q,2);row[14]=w->enabled;
        memcpy(row+16,w->keywords,64);
        int n=sqlite3_column_bytes(q,1);
        if(n>63){status=MCM_STATUS_INTERNAL_ERROR;break;}
        if(n) memcpy(row+80,sqlite3_column_text(q,1),(size_t)n);
        *size+=CARD_READ_SIZE;
    }
    sqlite3_finalize(q);
    return status;
}

static int valid_card_description(const uint8_t *bytes, size_t len) {
    uint8_t single_line[2001] = {0};
    size_t count = 0;
    if (len >= sizeof single_line) return 0;
    for (size_t i = 0; i < len; i++) {
        uint8_t c = bytes[i];
        if (!c) return 0;
        if ((c & 0xc0u) != 0x80u && ++count > 500) return 0;
        single_line[i] = (c == '\n' || c == '\r' || c == '\t') ? ' ' : c;
    }
    return mcm_valid_optional_text(single_line, len + 1);
}

static uint16_t store_card(market_store *s,uint32_t owner,const uint8_t *p,size_t length,market_store **next,uint32_t *result) {
    sqlite3 *db=s->runtime->db;
    uint32_t rule=read32(p+16),post=read32(p+20),private_budget=read32(p+24),public_budget=read32(p+28);
    const uint8_t *title=p+35,*note=p+99;
    int city=p[32],done=p[33],visible=p[34];
    if(city>5 || done>1 || visible>1 || private_budget>MCM_PRICE_MAX_CENTS || public_budget>MCM_PRICE_MAX_CENTS ||
       !wish_keyword_valid(title) || (note[0] && !wish_keyword_valid(note)) || !memchr(note,0,64))
        return MCM_STATUS_INVALID_MESSAGE;
    sqlite3_stmt *q=prepare(db,"SELECT body,rule FROM wish_card_save WHERE owner=? AND nonce=?");
    if(!q) return MCM_STATUS_INTERNAL_ERROR;
    sqlite3_bind_int64(q,1,owner);sqlite3_bind_blob(q,2,p,16,SQLITE_STATIC);
    int rc=sqlite3_step(q);
    if(rc==SQLITE_ROW){
        int same=sqlite3_column_bytes(q,0)==(int)length && !memcmp(sqlite3_column_blob(q,0),p,length);
        *result=(uint32_t)sqlite3_column_int64(q,1);sqlite3_finalize(q);
        return same ? 0 : MCM_STATUS_CONFLICT;
    }
    sqlite3_finalize(q);
    if(rc!=SQLITE_DONE) return MCM_STATUS_INTERNAL_ERROR;
    *next=malloc(sizeof **next);
    if(!*next) return MCM_STATUS_INTERNAL_ERROR;
    **next=*s;
    mcm_enhanced *e=&(*next)->enhanced;
    mcm_wish *w=NULL;
    size_t owned=0;
    for(size_t i=0;i<e->wish_count;i++){
        if(e->wishes[i].user_id==owner) owned++;
        if(rule && e->wishes[i].rule_id==rule) w=&e->wishes[i];
    }
    if(rule && (!w || w->user_id!=owner)) return MCM_STATUS_NOT_FOUND;
    if(!rule){
        if(post){
            q=prepare(db,"SELECT 1 FROM wanted_post w WHERE w.id=? AND w.owner=? AND w.status<>2 AND NOT EXISTS(SELECT 1 FROM wish_card c WHERE c.post=w.id)");
            if(!q) return MCM_STATUS_INTERNAL_ERROR;
            sqlite3_bind_int64(q,1,post); sqlite3_bind_int64(q,2,owner);
            rc=sqlite3_step(q); sqlite3_finalize(q);
            if(rc!=SQLITE_ROW) return rc==SQLITE_DONE?MCM_STATUS_NOT_FOUND:MCM_STATUS_INTERNAL_ERROR;
        }
        if(owned>=16 || e->wish_count>=MCM_MAX_WISHES || e->last_rule_id==UINT32_MAX) return MCM_STATUS_RESOURCE_LIMIT;
        w=&e->wishes[e->wish_count++];memset(w,0,sizeof *w);
        w->rule_id=rule=++e->last_rule_id;w->user_id=owner;w->enabled=1;w->start_item_id=s->last_item_id;
        if(post){
            q=prepare(db,"UPDATE wanted_post SET rule=? WHERE id=? AND owner=?");
            if(!q) return MCM_STATUS_INTERNAL_ERROR;
            sqlite3_bind_int64(q,1,rule); sqlite3_bind_int64(q,2,post); sqlite3_bind_int64(q,3,owner);
            if(finish(q)) return MCM_STATUS_INTERNAL_ERROR;
        }
    }
    int was_done=0;
    if(read32(p+16)){
        q=prepare(db,"SELECT c.done,COALESCE(c.post,(SELECT MAX(id) FROM wanted_post WHERE owner=?2 AND rule=?1 AND status<>2),0) FROM (SELECT 1) LEFT JOIN wish_card c ON c.rule=?1");
        if(!q) return MCM_STATUS_INTERNAL_ERROR;
        sqlite3_bind_int64(q,1,rule);sqlite3_bind_int64(q,2,owner);
        rc=sqlite3_step(q);
        int changed=rc==SQLITE_ROW && (uint32_t)sqlite3_column_int64(q,1)!=post;
        was_done=sqlite3_column_int(q,0);sqlite3_finalize(q);
        if(rc!=SQLITE_ROW) return MCM_STATUS_INTERNAL_ERROR;
        if(changed) return MCM_STATUS_CONFLICT;
    }
    if(post){
        q=prepare(db,"SELECT 1 FROM wanted_post WHERE id=? AND owner=? AND rule=?");
        if(!q) return MCM_STATUS_INTERNAL_ERROR;
        sqlite3_bind_int64(q,1,post);sqlite3_bind_int64(q,2,owner);sqlite3_bind_int64(q,3,rule);
        rc=sqlite3_step(q);sqlite3_finalize(q);
        if(rc!=SQLITE_ROW) return rc==SQLITE_DONE?MCM_STATUS_NOT_FOUND:MCM_STATUS_INTERNAL_ERROR;
    }
    if(visible){
        q=prepare(db,post?
            "UPDATE wanted_post SET title=?1,condition=?2,area=?3,budget=?4,status=?5,deadline=CASE WHEN deadline<date('now','+8 hours') THEN NULL ELSE deadline END WHERE id=?8 AND owner=?6 AND rule=?7":
            "INSERT INTO wanted_post(title,condition,area,budget,status,owner,rule) VALUES(?1,?2,?3,?4,?5,?6,?7)");
        if(!q) return MCM_STATUS_INTERNAL_ERROR;
        sqlite3_bind_text(q,1,(const char*)title,-1,SQLITE_STATIC);
        if(note[0]) sqlite3_bind_text(q,2,(const char*)note,-1,SQLITE_STATIC);
        sqlite3_bind_int(q,3,city==5?3:city==3?4:city==4?5:city);
        if(public_budget) sqlite3_bind_int64(q,4,public_budget);
        sqlite3_bind_int(q,5,done);sqlite3_bind_int64(q,6,owner);sqlite3_bind_int64(q,7,rule);
        if(post) sqlite3_bind_int64(q,8,post);
        if(finish(q)) return MCM_STATUS_INTERNAL_ERROR;
        if(!post) post=(uint32_t)sqlite3_last_insert_rowid(db);
    } else if(post) {
        q=prepare(db,"UPDATE wanted_post SET status=2 WHERE id=? AND owner=?");
        if(!q) return MCM_STATUS_INTERNAL_ERROR;
        sqlite3_bind_int64(q,1,post);sqlite3_bind_int64(q,2,owner);
        if(finish(q)) return MCM_STATUS_INTERNAL_ERROR;
    }
    q=prepare(db,"INSERT INTO wish_card(rule,city,note,done,post) VALUES(?,?,?,?,?) ON CONFLICT(rule) DO UPDATE SET city=excluded.city,note=excluded.note,done=excluded.done,post=excluded.post");
    if(!q) return MCM_STATUS_INTERNAL_ERROR;
    sqlite3_bind_int64(q,1,rule);sqlite3_bind_int(q,2,city);sqlite3_bind_text(q,3,(const char*)note,-1,SQLITE_STATIC);
    sqlite3_bind_int(q,4,done);sqlite3_bind_int64(q,5,visible?post:0);
    if(finish(q)) return MCM_STATUS_INTERNAL_ERROR;
    q=prepare(db,"INSERT OR REPLACE INTO wish_description(rule,owner,text) VALUES(?,?,?)");
    if(!q) return MCM_STATUS_INTERNAL_ERROR;
    sqlite3_bind_int64(q,1,rule); sqlite3_bind_int64(q,2,owner);
    sqlite3_bind_text(q,3,length>CARD_WRITE_SIZE?(const char*)p+CARD_WRITE_SIZE:(const char*)note,
        length>CARD_WRITE_SIZE?(int)(length-CARD_WRITE_SIZE):-1,SQLITE_STATIC);
    if(finish(q)) return MCM_STATUS_INTERNAL_ERROR;
    if(was_done && !done) { w->enabled=1; w->start_item_id=s->last_item_id; }
    if(done) w->enabled=0;
    memcpy(w->keywords,title,64);w->max_price=private_budget;e->revision++;
    if(campus_stage_core(s,*next,0)<0) return MCM_STATUS_INTERNAL_ERROR;
    q=prepare(db,"INSERT INTO wish_card_save(owner,nonce,body,rule) VALUES(?,?,?,?)");
    if(!q) return MCM_STATUS_INTERNAL_ERROR;
    sqlite3_bind_int64(q,1,owner);sqlite3_bind_blob(q,2,p,16,SQLITE_STATIC);sqlite3_bind_blob(q,3,p,(int)length,SQLITE_STATIC);sqlite3_bind_int64(q,4,rule);
    *result=rule;
    return finish(q);
}

uint16_t campus_wishes(market_store *s,uint32_t user,const mcm_header *h,const uint8_t *p,
                       uint8_t *out,size_t *size) {
    sqlite3 *db=s->runtime->db;
    if (h->message_type==MCM_MSG_WISH_CARDS) {
        if(!h->payload_length) return card_book(s,user,out,size);
        if(h->payload_length!=5 || p[0]>1) return MCM_STATUS_INVALID_MESSAGE;
        sqlite3_stmt *q=prepare(db,p[0]?
            "SELECT d.text FROM wish_description d JOIN wish_card c ON c.rule=d.rule JOIN wanted_post w ON w.id=c.post WHERE w.id=?1 AND w.owner=d.owner AND (w.status<>2 OR w.owner=?2)":
            "SELECT d.text FROM wish_description d WHERE d.rule=?1 AND d.owner=?2 AND NOT EXISTS(SELECT 1 FROM cancelled_wish x WHERE x.rule=d.rule)");
        if(!q) return MCM_STATUS_INTERNAL_ERROR;
        sqlite3_bind_int64(q,1,read32(p+1)); sqlite3_bind_int64(q,2,user);
        int rc=sqlite3_step(q);
        if(rc==SQLITE_ROW){
            int n=sqlite3_column_bytes(q,0);
            if(n<=2000){memcpy(out,sqlite3_column_text(q,0),(size_t)n);*size=(size_t)n;}
            else rc=SQLITE_ERROR;
        }
        sqlite3_finalize(q);
        return rc==SQLITE_ROW || rc==SQLITE_DONE ? 0 : MCM_STATUS_INTERNAL_ERROR;
    }
    if (h->message_type==MCM_MSG_WISH_CARD_SAVE) {
        if(h->payload_length<CARD_WRITE_SIZE || h->payload_length>CARD_WRITE_SIZE+2000 ||
           !valid_card_description(p+CARD_WRITE_SIZE,h->payload_length-CARD_WRITE_SIZE)) return MCM_STATUS_INVALID_MESSAGE;
        if(sqlite3_exec(db,"BEGIN IMMEDIATE",NULL,NULL,NULL)!=SQLITE_OK) return MCM_STATUS_INTERNAL_ERROR;
        market_store *next=NULL;uint32_t rule=0;
        uint16_t result=store_card(s,user,p,h->payload_length,&next,&rule);
        if(!result && sqlite3_exec(db,"COMMIT",NULL,NULL,NULL)!=SQLITE_OK) result=MCM_STATUS_INTERNAL_ERROR;
        if(result) sqlite3_exec(db,"ROLLBACK",NULL,NULL,NULL);
        else { if(next) *s=*next; put32(out,rule); *size=4; }
        free(next);
        return result;
    }
    if (h->message_type==MCM_MSG_WISH_PROMPTS)
        return h->payload_length ? MCM_STATUS_INVALID_MESSAGE : list_prompts(db,user,out,size);
    int manual=h->message_type==MCM_MSG_WISH_CANCEL;
    if (h->payload_length!=(manual?4u:9u) || !read32(p) ||
        (!manual && (!read32(p+4) || (p[8]!=KEEP && p[8]!=CANCEL)))) return MCM_STATUS_INVALID_MESSAGE;
    if (sqlite3_exec(db,"BEGIN IMMEDIATE",NULL,NULL,NULL)!=SQLITE_OK) return MCM_STATUS_INTERNAL_ERROR;
    market_store *candidate=NULL;
    uint16_t status=manual ? cancel_wish(s,user,read32(p),&candidate) : decide(s,user,p,&candidate);
    if (!status && sqlite3_exec(db,"COMMIT",NULL,NULL,NULL)!=SQLITE_OK) status=MCM_STATUS_INTERNAL_ERROR;
    if (status) sqlite3_exec(db,"ROLLBACK",NULL,NULL,NULL);
    else {
        if (candidate) { *s=*candidate; campus_refresh_badges(s); }
        *size=h->payload_length;
        memcpy(out,p,*size);
    }
    free(candidate);
    return status;
}
