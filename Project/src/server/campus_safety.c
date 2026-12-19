#include "campus_db.h"
#include "campus_incidents.h"
#include "campus_move.h"
#include "enhanced.h"
#include <string.h>

int campus_safety_schema(sqlite3 *db) {
    const char *ddl =
        "CREATE TABLE IF NOT EXISTS safety_report("
        "id INTEGER PRIMARY KEY CHECK(id BETWEEN 1 AND 4294967295),"
        "trade INTEGER NOT NULL REFERENCES order_terms(id),actor INTEGER NOT NULL,version INTEGER NOT NULL,"
        "reason TEXT NOT NULL,area INTEGER,place TEXT,time TEXT,buyer_confirmed INTEGER,seller_confirmed INTEGER,"
        "changed_place INTEGER,changed_time INTEGER,staff INTEGER,decision TEXT,created INTEGER DEFAULT(unixepoch()),"
        "UNIQUE(trade,actor,version,reason));"
        "CREATE INDEX IF NOT EXISTS safety_quota ON safety_report(actor,created);"
        "CREATE INDEX IF NOT EXISTS safety_actor ON safety_report(trade,actor,id);"
        "CREATE TABLE IF NOT EXISTS safety_submission(trade INTEGER,actor INTEGER,nonce BLOB,report INTEGER NOT NULL "
        "REFERENCES safety_report(id),PRIMARY KEY(trade,actor,nonce));"
        "CREATE TABLE IF NOT EXISTS safety_access(report INTEGER REFERENCES safety_report(id),staff INTEGER,"
        "action TEXT NOT NULL,at INTEGER DEFAULT(unixepoch()));";
    return sqlite3_exec(db,ddl,NULL,NULL,NULL)==SQLITE_OK ? 0 : -1;
}

static uint32_t read32(const uint8_t *p) {
    return (uint32_t)p[0]<<24 | (uint32_t)p[1]<<16 | (uint32_t)p[2]<<8 | p[3];
}
static void put32(uint8_t *p, uint32_t value) {
    p[0]=(uint8_t)(value>>24); p[1]=(uint8_t)(value>>16); p[2]=(uint8_t)(value>>8); p[3]=(uint8_t)value;
}

/* id, meeting version, handling status, canonical UTF-8 reason. */
enum { RECEIPT_SIZE=265, PAGE_LIMIT=15 };
#define RECEIPT_COLUMNS "r.id,r.version,CASE WHEN r.decision IS NOT NULL THEN 2 WHEN r.staff IS NOT NULL THEN 1 ELSE 0 END,r.reason"
static uint16_t receipt(sqlite3_stmt *q,uint8_t *out) {
    int length=sqlite3_column_bytes(q,3);
    if (length<=0 || length>=256) return MCM_STATUS_INTERNAL_ERROR;
    put32(out,(uint32_t)sqlite3_column_int64(q,0));
    put32(out+4,(uint32_t)sqlite3_column_int64(q,1));
    out[8]=(uint8_t)sqlite3_column_int(q,2);
    memset(out+9,0,256);
    memcpy(out+9,sqlite3_column_text(q,3),(size_t)length);
    return 0;
}

static uint16_t own_receipts(sqlite3 *db,uint32_t trade,uint32_t actor,uint32_t before,uint8_t *out,size_t *n) {
    sqlite3_stmt *q=NULL;
    const char *sql="SELECT " RECEIPT_COLUMNS " FROM safety_report r WHERE trade=?1 AND actor=?2 "
                    "AND (?3=0 OR id<?3) ORDER BY id DESC LIMIT 16";
    if (sqlite3_prepare_v2(db,sql,-1,&q,NULL)!=SQLITE_OK) return MCM_STATUS_INTERNAL_ERROR;
    sqlite3_bind_int64(q,1,trade); sqlite3_bind_int64(q,2,actor); sqlite3_bind_int64(q,3,before);
    *n=4;
    unsigned count=0;
    uint32_t last=0;
    int rc;
    uint16_t status=0;
    while ((rc=sqlite3_step(q))==SQLITE_ROW) {
        if (count==PAGE_LIMIT) { put32(out,last); break; }
        status=receipt(q,out+*n);
        if (status) break;
        last=(uint32_t)sqlite3_column_int64(q,0);
        count++; *n+=RECEIPT_SIZE;
    }
    sqlite3_finalize(q);
    return rc==SQLITE_DONE || rc==SQLITE_ROW ? status : MCM_STATUS_INTERNAL_ERROR;
}

static uint16_t own_decision(sqlite3 *db,uint32_t trade,uint32_t actor,uint32_t report,uint8_t *out,size_t *n) {
    sqlite3_stmt *q=NULL;
    if (sqlite3_prepare_v2(db,"SELECT decision FROM safety_report WHERE trade=? AND actor=? AND id=? AND decision IS NOT NULL",-1,&q,NULL)!=SQLITE_OK)
        return MCM_STATUS_INTERNAL_ERROR;
    sqlite3_bind_int64(q,1,trade); sqlite3_bind_int64(q,2,actor); sqlite3_bind_int64(q,3,report);
    int rc=sqlite3_step(q);
    uint16_t status=MCM_STATUS_INTERNAL_ERROR;
    if (rc==SQLITE_DONE) status=MCM_STATUS_NOT_FOUND;
    if (rc==SQLITE_ROW && sqlite3_column_bytes(q,0)<=4000) {
        *n=(size_t)sqlite3_column_bytes(q,0);
        memcpy(out,sqlite3_column_text(q,0),*n); status=0;
    }
    sqlite3_finalize(q);
    return status;
}

static uint16_t file_report(sqlite3 *db,const mcm_trade *trade,uint32_t actor,const uint8_t *p,uint8_t *out) {
    const uint8_t *nonce=p+8, *reason=p+24;
    uint32_t version=read32(p+4);
    const uint8_t empty[16]={0};
    if (!memcmp(nonce,empty,16) || !mcm_nonblank_single_line(reason,256)) return MCM_STATUS_INVALID_MESSAGE;
    if (sqlite3_exec(db,"BEGIN IMMEDIATE",NULL,NULL,NULL)!=SQLITE_OK) return MCM_STATUS_INTERNAL_ERROR;
    uint16_t status=MCM_STATUS_INTERNAL_ERROR;
    sqlite3_stmt *q=NULL;
    const char *prior="SELECT " RECEIPT_COLUMNS " FROM safety_submission s JOIN safety_report r ON r.id=s.report "
                      "WHERE s.trade=? AND s.actor=? AND s.nonce=?";
    if (sqlite3_prepare_v2(db,prior,-1,&q,NULL)!=SQLITE_OK) goto done;
    sqlite3_bind_int64(q,1,trade->trade_id); sqlite3_bind_int64(q,2,actor); sqlite3_bind_blob(q,3,nonce,16,SQLITE_STATIC);
    int rc=sqlite3_step(q);
    if (rc==SQLITE_ROW) {
        status=receipt(q,out);
        if (!status && (version!=read32(out+4) || memcmp(out+9,reason,256))) status=MCM_STATUS_CONFLICT;
        goto done;
    }
    if (rc!=SQLITE_DONE) goto done;
    sqlite3_finalize(q); q=NULL;
    if (sqlite3_prepare_v2(db,"SELECT id FROM safety_report WHERE trade=? AND actor=? AND version=? AND reason=?",-1,&q,NULL)!=SQLITE_OK) goto done;
    sqlite3_bind_int64(q,1,trade->trade_id); sqlite3_bind_int64(q,2,actor); sqlite3_bind_int64(q,3,version);
    sqlite3_bind_text(q,4,(const char *)reason,-1,SQLITE_STATIC);
    rc=sqlite3_step(q);
    if (rc!=SQLITE_DONE && rc!=SQLITE_ROW) goto done;
    sqlite3_int64 id=rc==SQLITE_ROW?sqlite3_column_int64(q,0):0;
    sqlite3_finalize(q); q=NULL;
    if (!id) {
        uint32_t now=move_now();
        if (trade->state!=MCM_TRADE_RESERVED) { status=MCM_STATUS_INVALID_STATE; goto done; }

        /* New filings copy exactly the version still visible to the actor; version zero has no proposal. */
        const char *freeze="INSERT INTO safety_report(trade,actor,version,reason,area,place,time,buyer_confirmed,seller_confirmed,changed_place,changed_time,created) "
            "SELECT t.id,?2,?3,?4,m.area,m.place,m.time,m.buyer_confirmed,m.seller_confirmed,m.changed_place,m.changed_time,?5 "
            "FROM order_terms t LEFT JOIN meeting m ON m.trade=t.id WHERE t.id=?1 AND coalesce(m.version,0)=?3 "
            "ON CONFLICT(trade,actor,version,reason) DO UPDATE SET reason=excluded.reason RETURNING id";
        if (sqlite3_prepare_v2(db,freeze,-1,&q,NULL)!=SQLITE_OK) goto done;
        sqlite3_bind_int64(q,1,trade->trade_id); sqlite3_bind_int64(q,2,actor); sqlite3_bind_int64(q,3,version);
        sqlite3_bind_text(q,4,(const char *)reason,-1,SQLITE_STATIC);
        sqlite3_bind_int64(q,5,now);
        rc=sqlite3_step(q);
        if (rc==SQLITE_DONE) { status=MCM_STATUS_CONFLICT; goto done; }
        if (rc!=SQLITE_ROW) goto done;
        id=sqlite3_column_int64(q,0);
        if (sqlite3_step(q)!=SQLITE_DONE) goto done;
        sqlite3_finalize(q); q=NULL;
    }
    status=campus_incident_handoff(db,trade,(uint32_t)id,0);
    if (status) goto done;
    status=MCM_STATUS_INTERNAL_ERROR;
    if (sqlite3_prepare_v2(db,"INSERT INTO safety_submission VALUES(?,?,?,?)",-1,&q,NULL)!=SQLITE_OK) goto done;
    sqlite3_bind_int64(q,1,trade->trade_id); sqlite3_bind_int64(q,2,actor);
    sqlite3_bind_blob(q,3,nonce,16,SQLITE_STATIC); sqlite3_bind_int64(q,4,id);
    if (sqlite3_step(q)!=SQLITE_DONE) goto done;
    sqlite3_finalize(q); q=NULL;
    if (sqlite3_prepare_v2(db,"SELECT " RECEIPT_COLUMNS " FROM safety_report r WHERE id=?",-1,&q,NULL)!=SQLITE_OK) goto done;
    sqlite3_bind_int64(q,1,id);
    if (sqlite3_step(q)!=SQLITE_ROW || receipt(q,out)) goto done;
    sqlite3_finalize(q); q=NULL;
    if (sqlite3_exec(db,"COMMIT",NULL,NULL,NULL)==SQLITE_OK) return 0;
done:
    sqlite3_finalize(q);
    sqlite3_exec(db,"ROLLBACK",NULL,NULL,NULL);
    return status;
}

uint16_t campus_safety(market_store *s,uint32_t actor,const mcm_header *h,const uint8_t *p,uint8_t *out,size_t *n) {
    int writing=h->message_type==MCM_MSG_SAFETY_FILE;
    if (writing ? h->payload_length!=280 : (h->payload_length!=8 && h->payload_length!=9))
        return MCM_STATUS_INVALID_MESSAGE;
    uint32_t id=read32(p);
    const mcm_trade *trade=NULL;
    for (size_t i=0;i<s->trade_count;i++)
        if (s->trades[i].trade_id==id) { trade=&s->trades[i]; break; }
    if (!trade || (trade->buyer_id!=actor && trade->seller_id!=actor)) return MCM_STATUS_NOT_FOUND;
    sqlite3 *db=s->runtime->db;
    if (writing) { *n=RECEIPT_SIZE; return file_report(db,trade,actor,p,out); }
    if (h->payload_length==8) return own_receipts(db,id,actor,read32(p+4),out,n);
    if (p[8]!=1) return MCM_STATUS_INVALID_MESSAGE;
    return own_decision(db,id,actor,read32(p+4),out,n);
}
