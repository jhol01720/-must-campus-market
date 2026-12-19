#include "campus_incidents.h"
#include "campus_media_checks.h"
#include "campus_move.h"
#include "campus_move_deals.h"

#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

typedef struct {
    uint32_t scene, deadline, previous;
    unsigned windows, items;
    const uint8_t *pairs;
    const uint8_t *rows;
    const uint8_t *entry[MOVE_LIMIT];
    unsigned lengths[MOVE_LIMIT];
    size_t remaining;
    uint32_t ids[MOVE_LIMIT], cities[MOVE_LIMIT];
} move_batch;

static uint32_t read32(const uint8_t *p) {
    return (uint32_t)p[0]<<24 | (uint32_t)p[1]<<16 | (uint32_t)p[2]<<8 | p[3];
}

static void put32(uint8_t *p,uint32_t x) {
    p[0]=(uint8_t)(x>>24); p[1]=(uint8_t)(x>>16);
    p[2]=(uint8_t)(x>>8); p[3]=(uint8_t)x;
}

uint32_t move_now(void) {
    const char *path=getenv("MCM_MOVE_CLOCK_FILE");
    if (path && *path) {
        FILE *clock_file=fopen(path,"r");
        uint64_t value;
        char extra;
        if (clock_file) {
            int fields=fscanf(clock_file,"%" SCNu64 " %c",&value,&extra);
            fclose(clock_file);
            if (fields==1 && value<=UINT32_MAX) return (uint32_t)value;
        }
        /* A broken explicit test clock must never open expired stock. */
        return UINT32_MAX;
    }
    time_t now=time(NULL);
    return now<0 || (uint64_t)now>UINT32_MAX ? UINT32_MAX : (uint32_t)now;
}

int campus_move_schema(sqlite3 *db) {
    const char *sql=
        "CREATE TABLE IF NOT EXISTS move_batch(id INTEGER PRIMARY KEY CHECK(id BETWEEN 1 AND 4294967295),"
        "owner INTEGER NOT NULL,scene INTEGER NOT NULL CHECK(scene BETWEEN 2 AND 4),deadline INTEGER NOT NULL);"
        "CREATE INDEX IF NOT EXISTS move_due ON move_batch(owner,deadline);"
        "CREATE TABLE IF NOT EXISTS move_window(batch INTEGER NOT NULL REFERENCES move_batch(id),"
        "start INTEGER NOT NULL,end INTEGER NOT NULL CHECK(start<end),PRIMARY KEY(batch,start,end));"
        "CREATE TABLE IF NOT EXISTS move_member(batch INTEGER NOT NULL REFERENCES move_batch(id),"
        "item INTEGER NOT NULL REFERENCES catalog(id),PRIMARY KEY(batch,item));"
        "CREATE TABLE IF NOT EXISTS move_current(item INTEGER PRIMARY KEY,batch INTEGER NOT NULL,"
        "FOREIGN KEY(batch,item) REFERENCES move_member(batch,item));"
        "CREATE INDEX IF NOT EXISTS move_current_batch ON move_current(batch,item);"
        "CREATE TABLE IF NOT EXISTS move_receipt(owner INTEGER NOT NULL,nonce BLOB NOT NULL,kind INTEGER NOT NULL,"
        "payload BLOB NOT NULL,result BLOB NOT NULL,PRIMARY KEY(owner,nonce));"
        "CREATE TABLE IF NOT EXISTS move_reminder(batch INTEGER PRIMARY KEY REFERENCES move_batch(id),owner INTEGER NOT NULL);";
    if (sqlite3_exec(db,sql,NULL,NULL,NULL)!=SQLITE_OK) return -1;
    return campus_move_deals_schema(db);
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

/* Bind a statement with up to three integer parameters. */
static int write_numbers(sqlite3 *db,const char *sql,uint32_t a,uint32_t b,uint32_t c) {
    sqlite3_stmt *q=prepare(db,sql);
    if (!q) return -1;
    const uint32_t values[]={a,b,c};
    int count=sqlite3_bind_parameter_count(q);
    for (int i=0;i<count;i++) sqlite3_bind_int64(q,i+1,values[i]);
    return finish(q);
}

size_t move_receipt_body(uint8_t *body,uint8_t opcode,uint32_t batch,uint32_t offer,uint32_t trade,
                         const uint32_t *items,size_t count) {
    body[0]=opcode;
    put32(body+1,batch); put32(body+5,offer); put32(body+9,trade); body[13]=(uint8_t)count;
    for (size_t i=0;i<count;i++) put32(body+14+4*i,items[i]);
    return 14+4*count;
}

uint16_t move_replay(sqlite3 *db,uint32_t user,uint8_t opcode,const uint8_t *p,size_t len,
                     uint8_t *body,size_t *n) {
    const uint8_t zero[16]={0};
    if (len<16 || !memcmp(p,zero,16)) return MCM_STATUS_INVALID_MESSAGE;
    sqlite3_stmt *q=prepare(db,"SELECT kind,payload,result FROM move_receipt WHERE owner=? AND nonce=?");
    if (!q) return MCM_STATUS_INTERNAL_ERROR;
    sqlite3_bind_int64(q,1,user); sqlite3_bind_blob(q,2,p,16,SQLITE_STATIC);
    uint16_t status=MCM_STATUS_INTERNAL_ERROR;
    int rc=sqlite3_step(q);
    if (rc==SQLITE_DONE) status=MCM_STATUS_NOT_FOUND;
    if (rc==SQLITE_ROW) {
        int size=sqlite3_column_bytes(q,2);
        if (opcode!=MCM_MSG_MOVE_RECEIPT &&
            (sqlite3_column_int(q,0)!=opcode || (size_t)sqlite3_column_bytes(q,1)!=len-16 ||
             (len>16 && memcmp(sqlite3_column_blob(q,1),p+16,len-16)))) status=MCM_STATUS_CONFLICT;
        else if (size>=14 && size<=MOVE_RECEIPT_MAX) {
            const uint8_t *saved=sqlite3_column_blob(q,2);
            if (size==14+4*saved[13]) {
                memcpy(body,saved,(size_t)size); *n=(size_t)size; status=0;
            }
        }
    }
    sqlite3_finalize(q);
    return status;
}

int move_save_receipt(sqlite3 *db,uint32_t user,uint8_t opcode,const uint8_t *p,size_t len,
                      const uint8_t *body,size_t n) {
    sqlite3_stmt *q=prepare(db,"INSERT INTO move_receipt(owner,nonce,kind,payload,result) VALUES(?,?,?,?,?)");
    if (!q) return -1;
    sqlite3_bind_int64(q,1,user); sqlite3_bind_blob(q,2,p,16,SQLITE_STATIC);
    sqlite3_bind_int(q,3,opcode); sqlite3_bind_blob(q,4,p+16,(int)(len-16),SQLITE_STATIC);
    sqlite3_bind_blob(q,5,body,(int)n,SQLITE_STATIC);
    return finish(q);
}

static uint16_t parse_batch(move_batch *b,uint8_t type,const uint8_t *p,size_t len,uint32_t now) {
    size_t at=16;
    if (type==MCM_MSG_MOVE_PUBLISH) {
        if (len<at+6) return MCM_STATUS_INVALID_MESSAGE;
        b->scene=p[at++];
        if (b->scene<2 || b->scene>4) return MCM_STATUS_INVALID_MESSAGE;
    } else {
        if (len<at+9 || !read32(p+at)) return MCM_STATUS_INVALID_MESSAGE;
        b->previous=read32(p+at); at+=4;
    }
    b->deadline=read32(p+at); at+=4;
    b->windows=p[at++];
    if (b->deadline<=now || !b->windows || b->windows>MOVE_LIMIT || len<at+8*b->windows+1)
        return MCM_STATUS_INVALID_MESSAGE;
    b->pairs=p+at;
    for (unsigned i=0;i<b->windows;i++,at+=8) {
        uint32_t start=read32(p+at),end=read32(p+at+4);
        if (start>=end || end>b->deadline || end<=now) return MCM_STATUS_INVALID_MESSAGE;
        for (unsigned j=0;j<i;j++) {
            if (!memcmp(p+at,b->pairs+8*j,8)) return MCM_STATUS_INVALID_MESSAGE;
        }
    }
    b->items=p[at++];
    if (!b->items || b->items>MOVE_LIMIT) return MCM_STATUS_INVALID_MESSAGE;
    b->rows=p+at; b->remaining=len-at;
    return 0;
}

static uint16_t row_error(market_store *s,unsigned row,const char *field,uint16_t status) {
    snprintf(s->runtime->move_row_error,sizeof s->runtime->move_row_error,"item %u: %s",row+1,field);
    return status;
}

static uint16_t publish_items(market_store *next,uint32_t user,const mcm_header *h,move_batch *b) {
    size_t at=0;
    uint8_t encoded[MCM_MAX_FRAME_SIZE];
    for (unsigned i=0;i<b->items;i++) {
        if (b->remaining-at<3) return row_error(next,i,"body",MCM_STATUS_INVALID_MESSAGE);
        const uint8_t *row=b->rows+at;
        b->cities[i]=row[0] ? row[0] : b->scene;
        if (b->cities[i]>4) return row_error(next,i,"city",MCM_STATUS_INVALID_MESSAGE);
        unsigned len=(unsigned)row[1]<<8 | row[2];
        at+=3;
        if ((len!=424 && len!=428 && !campus_declared(len)) || b->remaining-at<len)
            return row_error(next,i,"body",MCM_STATUS_INVALID_MESSAGE);
        const uint8_t *item=b->rows+at;
        b->entry[i]=item; b->lengths[i]=len;
        at+=len;
        if(campus_declared(len)) {
            if(!campus_declarations_valid(item,len)) return row_error(next,i,"declarations",MCM_STATUS_INVALID_MESSAGE);
            len-=3;
        }
        if (!mcm_nonblank_single_line(item,64)) return row_error(next,i,"title",MCM_STATUS_INVALID_MESSAGE);
        if (!mcm_valid_optional_text(item+64,256)) return row_error(next,i,"description",MCM_STATUS_INVALID_MESSAGE);
        uint32_t price=read32(item+320),high=len==428 ? read32(item+424) : 0;
        if (price>MCM_PRICE_MAX_CENTS || (len==424 && !price) ||
            (len==428 && ((price==0)!=(high==0) || price>high || high>MCM_PRICE_MAX_CENTS)))
            return row_error(next,i,"pricing",MCM_STATUS_INVALID_MESSAGE);
        mcm_header nested=*h;
        nested.message_type=MCM_MSG_POST_PHOTOS; nested.payload_length=len;
        size_t n=0;
        uint16_t status=market_dispatch(next,user,&nested,item,encoded,sizeof encoded,&n);
        if (status) return row_error(next,i,status==MCM_STATUS_RESOURCE_LIMIT ? "capacity" : "images",status);
        b->ids[i]=next->last_item_id;
    }
    return at==b->remaining ? 0 : MCM_STATUS_INVALID_MESSAGE;
}

static uint16_t choose_renewals(market_store *next,uint32_t user,move_batch *b) {
    if (b->remaining!=4*b->items) return MCM_STATUS_INVALID_MESSAGE;
    sqlite3 *db=next->runtime->db;
    sqlite3_stmt *q=prepare(db,"SELECT owner,scene,deadline FROM move_batch WHERE id=?");
    if (!q) return MCM_STATUS_INTERNAL_ERROR;
    sqlite3_bind_int64(q,1,b->previous);
    int rc=sqlite3_step(q);
    uint16_t status=0;
    if (rc!=SQLITE_ROW) status=rc==SQLITE_DONE ? MCM_STATUS_NOT_FOUND : MCM_STATUS_INTERNAL_ERROR;
    else if (sqlite3_column_int64(q,0)!=user) status=MCM_STATUS_FORBIDDEN;
    else b->scene=(uint32_t)sqlite3_column_int(q,1);
    sqlite3_finalize(q);
    if (status) return status;

    q=prepare(db,"SELECT c.state,m.batch FROM move_member h JOIN catalog c ON c.id=h.item "
                 "JOIN move_current m ON m.item=h.item WHERE h.batch=? AND h.item=?");
    if (!q) return MCM_STATUS_INTERNAL_ERROR;
    unsigned eligible=0;
    for (unsigned i=0;i<b->items;i++) {
        uint32_t item=read32(b->rows+i*4);
        for (unsigned j=0;j<i;j++) if (read32(b->rows+j*4)==item) status=MCM_STATUS_INVALID_MESSAGE;
        if (status) break;
        sqlite3_bind_int64(q,1,b->previous); sqlite3_bind_int64(q,2,item);
        rc=sqlite3_step(q);
        if (rc!=SQLITE_ROW) { status=rc==SQLITE_DONE ? MCM_STATUS_NOT_FOUND : MCM_STATUS_INTERNAL_ERROR; break; }
        if (sqlite3_column_int(q,0)==MCM_ITEM_AVAILABLE && sqlite3_column_int64(q,1)==b->previous) {
            status=campus_move_reset_terms(next,item);
            if (status) break;
            b->ids[eligible++]=item;
        }
        sqlite3_reset(q);
    }
    sqlite3_finalize(q);
    b->items=eligible;
    return !status && !eligible ? MCM_STATUS_INVALID_STATE : status;
}

static int record_due(sqlite3 *db,uint32_t owner,uint32_t now) {
    return write_numbers(db,"INSERT OR IGNORE INTO move_reminder(batch,owner) "
        "SELECT b.id,b.owner FROM move_batch b WHERE b.owner=? AND b.deadline<=? AND EXISTS("
        "SELECT 1 FROM move_current m JOIN catalog c ON c.id=m.item WHERE m.batch=b.id AND c.state=1)",owner,now,0);
}

static int store_batch(sqlite3 *db,uint32_t user,const move_batch *b,uint32_t *batch) {
    if (write_numbers(db,"INSERT INTO move_batch(owner,scene,deadline) VALUES(?,?,?)",user,b->scene,b->deadline)<0)
        return -1;
    *batch=(uint32_t)sqlite3_last_insert_rowid(db);
    for (unsigned i=0;i<b->windows;i++) {
        const uint8_t *w=b->pairs+8*i;
        if (write_numbers(db,"INSERT INTO move_window VALUES(?,?,?)",*batch,read32(w),read32(w+4))<0) return -1;
    }
    for (unsigned i=0;i<b->items;i++) {
        uint32_t item=b->ids[i];
        if ((!b->previous && write_numbers(db,"UPDATE catalog SET city=? WHERE id=?",b->cities[i],item,0)<0) ||
            write_numbers(db,"INSERT INTO move_member VALUES(?,?)",*batch,item,0)<0 ||
            write_numbers(db,"INSERT INTO move_current(item,batch) VALUES(?,?) "
                             "ON CONFLICT(item) DO UPDATE SET batch=excluded.batch",item,*batch,0)<0) return -1;
    }
    return 0;
}

static uint16_t write_batch(market_store *s,uint32_t user,const mcm_header *h,const uint8_t *p,
                            uint8_t *out,size_t *n) {
    sqlite3 *db=s->runtime->db;
    if (sqlite3_exec(db,"BEGIN IMMEDIATE",NULL,NULL,NULL)!=SQLITE_OK) return MCM_STATUS_INTERNAL_ERROR;
    market_store *next=NULL;
    move_batch b={0};
    uint16_t status=move_replay(db,user,h->message_type,p,h->payload_length,out,n);
    if (status!=MCM_STATUS_NOT_FOUND) goto done;
    uint32_t now=move_now(),batch=0;
    status=campus_publish_guard(db,user);
    if (status) goto done;
    status=parse_batch(&b,h->message_type,p,h->payload_length,now);
    if (status) goto done;
    next=malloc(sizeof *next);
    if (!next) { status=MCM_STATUS_INTERNAL_ERROR; goto done; }
    *next=*s;
    status=b.previous ? choose_renewals(next,user,&b) : publish_items(next,user,h,&b);
    if (status) goto done;
    status=MCM_STATUS_INTERNAL_ERROR;
    if (b.previous && record_due(db,user,now)<0) goto done;
    if (campus_stage_core(s,next,b.scene)<0 || store_batch(db,user,&b,&batch)<0) goto done;
    for (unsigned i=0; !b.previous && i<b.items; i++)
        if(campus_bind_declarations(db,b.entry[i],b.lengths[i])<0) goto done;
    *n=move_receipt_body(out,h->message_type,batch,0,0,b.ids,b.items);
    if (move_save_receipt(db,user,h->message_type,p,h->payload_length,out,*n)<0 ||
        sqlite3_exec(db,"COMMIT",NULL,NULL,NULL)!=SQLITE_OK) goto done;
    *s=*next;
    campus_refresh_badges(s);
    free(next);
    return 0;
done:
    sqlite3_exec(db,"ROLLBACK",NULL,NULL,NULL);
    free(next);
    return status;
}

static uint16_t metadata(sqlite3 *db,uint32_t item,uint8_t *out,size_t *n) {
    sqlite3_stmt *q=prepare(db,"SELECT b.id,b.scene,b.deadline FROM catalog c LEFT JOIN move_current m ON m.item=c.id "
                                "LEFT JOIN move_batch b ON b.id=m.batch WHERE c.id=?");
    if (!q) return MCM_STATUS_INTERNAL_ERROR;
    sqlite3_bind_int64(q,1,item);
    int rc=sqlite3_step(q);
    if (rc!=SQLITE_ROW) {
        sqlite3_finalize(q);
        return rc==SQLITE_DONE ? MCM_STATUS_NOT_FOUND : MCM_STATUS_INTERNAL_ERROR;
    }
    uint32_t batch=(uint32_t)sqlite3_column_int64(q,0);
    put32(out,batch); *n=4;
    if (batch) {
        out[4]=(uint8_t)sqlite3_column_int(q,1); put32(out+5,(uint32_t)sqlite3_column_int64(q,2));
        put32(out+9,move_now()); out[13]=0; *n=14;
    }
    sqlite3_finalize(q);
    if (!batch) return 0;
    q=prepare(db,"SELECT start,end FROM move_window WHERE batch=? ORDER BY start,end");
    if (!q) return MCM_STATUS_INTERNAL_ERROR;
    sqlite3_bind_int64(q,1,batch);
    while ((rc=sqlite3_step(q))==SQLITE_ROW) {
        if (out[13]>=MOVE_LIMIT) break;
        put32(out+*n,(uint32_t)sqlite3_column_int64(q,0)); put32(out+*n+4,(uint32_t)sqlite3_column_int64(q,1));
        ++out[13]; *n+=8;
    }
    sqlite3_finalize(q);
    return rc==SQLITE_DONE && out[13] ? 0 : MCM_STATUS_INTERNAL_ERROR;
}

static uint16_t reminders(sqlite3 *db,uint32_t user,uint8_t *out,size_t *n) {
    if (record_due(db,user,move_now())<0) return MCM_STATUS_INTERNAL_ERROR;
    sqlite3_stmt *q=prepare(db,"SELECT r.batch FROM move_reminder r WHERE owner=? AND EXISTS (SELECT 1 "
                               "FROM move_current m JOIN catalog c ON c.id=m.item WHERE m.batch=r.batch AND c.state=1) "
                               "ORDER BY r.batch DESC");
    if (!q) return MCM_STATUS_INTERNAL_ERROR;
    sqlite3_bind_int64(q,1,user);
    int rc;
    *n=0;
    while ((rc=sqlite3_step(q))==SQLITE_ROW) {
        if (*n+4>MCM_MAX_PAYLOAD_SIZE) break;
        put32(out+*n,(uint32_t)sqlite3_column_int64(q,0)); *n+=4;
    }
    sqlite3_finalize(q);
    return rc==SQLITE_DONE ? 0 : MCM_STATUS_INTERNAL_ERROR;
}

uint16_t campus_move(market_store *s,uint32_t user,const mcm_header *h,const uint8_t *p,uint8_t *out,size_t *n) {
    sqlite3 *db=s->runtime->db;
    switch (h->message_type) {
    case MCM_MSG_MOVE_PUBLISH: case MCM_MSG_MOVE_RENEW:
        return write_batch(s,user,h,p,out,n);
    case MCM_MSG_MOVE_DETAIL:
        if (h->payload_length!=4 || !read32(p)) return MCM_STATUS_INVALID_MESSAGE;
        return metadata(db,read32(p),out,n);
    case MCM_MSG_MOVE_RECEIPT:
        if (h->payload_length!=16) return MCM_STATUS_INVALID_MESSAGE;
        return move_replay(db,user,h->message_type,p,h->payload_length,out,n);
    case MCM_MSG_MOVE_REMINDERS:
        if (h->payload_length) return MCM_STATUS_INVALID_MESSAGE;
        return reminders(db,user,out,n);
    default:
        return campus_move_deals(s,user,h,p,out,n);
    }
}
