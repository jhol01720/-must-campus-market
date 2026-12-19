#include "campus_db.h"
#include <string.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>

#define INVALID MCM_STATUS_INVALID_MESSAGE
#define FORBIDDEN MCM_STATUS_FORBIDDEN
#define CONFLICT MCM_STATUS_CONFLICT
#define INTERNAL MCM_STATUS_INTERNAL_ERROR

int campus_rental_schema(sqlite3 *db) {
    return sqlite3_exec(db,
        "CREATE TABLE IF NOT EXISTS rental_item("
        "id INTEGER PRIMARY KEY,owner INTEGER NOT NULL,title TEXT NOT NULL,description TEXT NOT NULL,"
        "area TEXT NOT NULL,photo TEXT NOT NULL UNIQUE REFERENCES media_asset(ref),"
        "start INTEGER,end INTEGER,rate_kind TEXT NOT NULL,rate INTEGER,deposit_kind TEXT NOT NULL,deposit INTEGER);"
        "CREATE TABLE IF NOT EXISTS rental_order("
        "id INTEGER PRIMARY KEY,item INTEGER NOT NULL REFERENCES rental_item(id),borrower INTEGER NOT NULL,"
        "state TEXT NOT NULL DEFAULT 'pending',version INTEGER NOT NULL DEFAULT 1,active INTEGER,"
        "given INTEGER NOT NULL DEFAULT 0,taken INTEGER NOT NULL DEFAULT 0,"
        "returned INTEGER NOT NULL DEFAULT 0,received INTEGER NOT NULL DEFAULT 0);"
        "CREATE INDEX IF NOT EXISTS rental_item_orders ON rental_order(item,state);"
        "CREATE TABLE IF NOT EXISTS rental_terms("
        "id INTEGER REFERENCES rental_order(id),version INTEGER,start INTEGER NOT NULL,end INTEGER NOT NULL,"
        "rent INTEGER,deposit INTEGER,conditions TEXT NOT NULL DEFAULT '',"
        "owner_ok INTEGER NOT NULL DEFAULT 0,borrower_ok INTEGER NOT NULL DEFAULT 0,PRIMARY KEY(id,version));"
        "CREATE TABLE IF NOT EXISTS rental_note("
        "id INTEGER PRIMARY KEY,agreement INTEGER REFERENCES rental_order(id),sender INTEGER NOT NULL,body TEXT NOT NULL);"
        "CREATE TABLE IF NOT EXISTS rental_receipt("
        "actor INTEGER,nonce TEXT,payload TEXT,result TEXT NOT NULL,PRIMARY KEY(actor,nonce));"
        "CREATE VIEW IF NOT EXISTS rental_agreement AS SELECT o.id,o.item,o.borrower,i.owner,i.title,o.state,o.version,"
        "t.start,t.end,t.rent,t.deposit,t.conditions,t.owner_ok,t.borrower_ok,"
        "o.given,o.taken,o.returned,o.received,a.start AS active_start,a.end AS active_end,"
        "a.rent AS active_rent,a.deposit AS active_deposit,a.conditions AS active_conditions,"
        "EXISTS(SELECT 1 FROM rental_order prior JOIN rental_terms pt ON pt.id=prior.id AND pt.version=prior.active "
        "WHERE prior.item=o.item AND prior.id<>o.id AND prior.state IN('reserved','borrowing')"
        " AND (prior.given OR prior.taken) AND pt.start<a.start) AS blocked "
        "FROM rental_order o JOIN rental_item i ON i.id=o.item JOIN rental_terms t ON t.id=o.id AND t.version=o.version "
        "LEFT JOIN rental_terms a ON a.id=o.id AND a.version=o.active;",
        NULL,NULL,NULL)==SQLITE_OK ? 0 : -1;
}

#define ARG(name) "json_extract(?1,'$." name "')"
#define IS(name,type) "json_type(?1,'$." name "')='" type "'"
#define OPTIONAL(name) "coalesce(json_type(?1,'$." name "'),'null')='null'"
#define STR(name,min,max) IS(name,"text") " AND length(CAST(" ARG(name) " AS BLOB)) BETWEEN " #min " AND " #max \
    " AND length(CAST(json_quote(" ARG(name) ") AS BLOB))<=" #max "+20 AND instr(" ARG(name) ",char(0))=0"
#define NUM(name,min,max) IS(name,"integer") " AND " ARG(name) " BETWEEN " #min " AND " #max
#define RANGE NUM("start",1,253402300799) " AND " NUM("end",1,253402300799) " AND " ARG("end") ">" ARG("start")
#define MONEY(name) NUM(name,0,9999999)
#define ID ARG("id")
#define ITEM ARG("item")
#define VERSION ARG("version")
#define LIMIT " LIMIT 4"
#define ITEM_JSON "json_object('id',i.id,'owner',i.owner,'title',i.title,'description',i.description,'area',i.area,'photo',i.photo," \
    "'start',i.start,'end',i.end,'rate_kind',i.rate_kind,'rate',i.rate,'deposit_kind',i.deposit_kind,'deposit',i.deposit," \
    "'availability',CASE WHEN " ARG("start") " IS NULL THEN CASE WHEN i.start IS NULL THEN 'negotiable' ELSE 'available' END " \
    "WHEN i.start IS NOT NULL AND (i.start>" ARG("start") " OR i.end<" ARG("end") ") THEN 'unavailable' " \
    "WHEN EXISTS(SELECT 1 FROM rental_order o JOIN rental_terms t ON t.id=o.id AND t.version=o.active " \
    "WHERE o.item=i.id AND o.state IN('reserved','borrowing') AND t.start<" ARG("end") " AND t.end>" ARG("start") ") THEN 'booked' " \
    "WHEN i.start IS NULL THEN 'negotiable' ELSE 'available' END)"
#define ORDER_JSON "json_object('id',id,'item',item,'borrower',borrower,'owner',owner,'title',title,'state',state,'version',version," \
    "'start',start,'end',end,'rent',rent,'deposit',deposit,'conditions',conditions,'owner_ok',owner_ok,'borrower_ok',borrower_ok," \
    "'given',given,'taken',taken,'returned',returned,'received',received,'active_start',active_start,'active_end',active_end," \
    "'active_rent',active_rent,'active_deposit',active_deposit,'active_conditions',active_conditions,'overdue',coalesce(state IN('reserved','borrowing') AND active_end<=?4,0),'blocked',blocked)"

static sqlite3_int64 rental_now(void) {
    const char *path=getenv("MCM_RENTAL_CLOCK_FILE");
    if (!path || !*path) return (sqlite3_int64)time(NULL);
    FILE *file=fopen(path,"r");
    long long now;
    char extra;
    if (!file) return 253402300799;
    int fields=fscanf(file,"%lld %c",&now,&extra);
    fclose(file);
    return fields==1 && now>0 && now<253402300799 ? (sqlite3_int64)now : 253402300799;
}

static sqlite3_stmt *query(sqlite3 *db, const char *sql, const char *json, size_t size, uint32_t actor, sqlite3_int64 id) {
    sqlite3_stmt *q=NULL;
    if (sqlite3_prepare_v2(db,sql,-1,&q,NULL)!=SQLITE_OK) return NULL;
    int count=sqlite3_bind_parameter_count(q);
    if (count>=1) sqlite3_bind_text(q,1,json,(int)size,SQLITE_STATIC);
    if (count>=2) sqlite3_bind_int64(q,2,actor);
    if (count>=3) sqlite3_bind_int64(q,3,id);
    if (count>=4) sqlite3_bind_int64(q,4,rental_now());
    return q;
}

typedef struct {
    sqlite3 *db;
    const char *json;
    size_t length;
    uint32_t actor;
    sqlite3_int64 id;
} rental_request;

static int change(rental_request r,const char *sql) {
    sqlite3_stmt *q=query(r.db,sql,r.json,r.length,r.actor,r.id);
    if (!q) return -1;
    int rc=sqlite3_step(q);
    sqlite3_finalize(q);
    return rc==SQLITE_DONE ? sqlite3_changes(r.db) : -1;
}

static uint16_t reply(rental_request r,const char *sql,uint8_t *out,size_t *length) {
    sqlite3_stmt *q=query(r.db,sql,r.json,r.length,r.actor,r.id);
    if (!q) return INTERNAL;
    int rc=sqlite3_step(q);
    uint16_t status=INTERNAL;
    if (rc==SQLITE_ROW && sqlite3_column_type(q,0)==SQLITE_TEXT) {
        int count=sqlite3_column_bytes(q,0);
        if (count>0 && (unsigned)count<=MCM_MAX_PAYLOAD_SIZE) {
            memcpy(out,sqlite3_column_text(q,0),(size_t)count);
            *length=(size_t)count;
            status=0;
        }
    } else if (rc==SQLITE_DONE) status=MCM_STATUS_NOT_FOUND;
    sqlite3_finalize(q);
    return status;
}

static uint16_t list(rental_request r,const char *action,uint8_t *out,size_t *n) {
    const char *sql;
    if (!strcmp(action,"items")) {
        sql="SELECT json_group_array(json(row)) FROM (SELECT " ITEM_JSON " AS row FROM rental_item i "
            "WHERE i.id>coalesce(" ARG("after") ",0) AND (?2>0) AND "
            " (" ARG("area") " IS NULL OR i.area=" ARG("area") ") "
            "AND (" ARG("search") " IS NULL OR instr(i.title," ARG("search") ")>0) "
            "ORDER BY i.id" LIMIT ")";
    } else if (!strcmp(action,"orders")) {
        sql="SELECT json_group_array(json(row)) FROM (SELECT " ORDER_JSON " AS row FROM rental_agreement "
            "WHERE ?2 IN(owner,borrower) AND id>coalesce(" ARG("after") ",0) ORDER BY id" LIMIT ")";
    } else if (!strcmp(action,"notes")) {
        sql="SELECT json_group_array(json(row)) FROM (SELECT json_object('id',n.id,'sender',n.sender,'body',n.body) AS row "
            "FROM rental_note n JOIN rental_agreement a ON a.id=n.agreement "
            "WHERE a.id=" ID " AND ?2 IN(a.owner,a.borrower) AND n.id>coalesce(" ARG("after") ",0) ORDER BY n.id" LIMIT ")";
    } else return INVALID;
    return reply(r,sql,out,n);
}

static uint16_t publish(rental_request *r) {
    int n=change(*r,"INSERT INTO rental_item(owner,title,description,area,photo,start,end,rate_kind,rate,deposit_kind,deposit) "
        "SELECT ?2," ARG("title") "," ARG("description") "," ARG("area") "," ARG("photo") "," ARG("start") "," ARG("end") ","
        ARG("rate_kind") ",CASE WHEN " ARG("rate_kind") "='free' THEN 0 ELSE " ARG("rate") " END,"
        ARG("deposit_kind") ",CASE WHEN " ARG("deposit_kind") "='none' THEN 0 ELSE " ARG("deposit") " END "
        "WHERE " STR("title",1,100) " AND length(trim(" ARG("title") "))>0 AND " STR("description",1,240)
        " AND " ARG("area") " IN('macau_campus','macau_offcampus','zhuhai') AND ((" RANGE ") OR (" OPTIONAL("start") " AND " OPTIONAL("end") "))"
        " AND ((" ARG("rate_kind") " IN('free','negotiable') AND " OPTIONAL("rate") ") OR (" ARG("rate_kind")
        " IN('session','day','week','month') AND " NUM("rate",1,9999999) "))"
        " AND ((" ARG("deposit_kind") " IN('none','negotiable') AND " OPTIONAL("deposit") ") OR (" ARG("deposit_kind")
        "='fixed' AND " NUM("deposit",1,9999999) "))"
        " AND EXISTS(SELECT 1 FROM media_asset WHERE ref=" ARG("photo") " AND owner=?2 AND item IS NULL)"
        " AND NOT EXISTS(SELECT 1 FROM message_media WHERE ref=" ARG("photo") ")"
        " AND NOT EXISTS(SELECT 1 FROM incident_media WHERE ref=" ARG("photo") ")"
        " AND NOT EXISTS(SELECT 1 FROM rental_item WHERE photo=" ARG("photo") ")");
    if (n>0) r->id=sqlite3_last_insert_rowid(r->db);
    return n<0 ? INTERNAL : n ? 0 : INVALID;
}

static uint16_t request(rental_request *r) {
    int n=change(*r,"INSERT INTO rental_order(item,borrower) SELECT id,?2 FROM rental_item "
        "WHERE id=" ITEM " AND owner<>?2 AND ((" RANGE " AND " ARG("start") ">?4"
        " AND (start IS NULL OR (start<=" ARG("start") " AND end>=" ARG("end") ")))"
        " OR (" OPTIONAL("start") " AND " OPTIONAL("end") "))");
    if (n<=0) return n<0 ? INTERNAL : INVALID;
    r->id=sqlite3_last_insert_rowid(r->db);
    n=change(*r,"INSERT INTO rental_terms(id,version,start,end,rent,deposit) "
        "SELECT o.id,1,coalesce(" ARG("start") ",0),coalesce(" ARG("end") ",0),"
        "CASE WHEN i.rate_kind='free' THEN 0 WHEN i.rate_kind='session' THEN i.rate END,i.deposit "
        "FROM rental_order o JOIN rental_item i ON i.id=o.item WHERE o.id=?3");
    return n==1 ? 0 : INTERNAL;
}

static uint16_t revise(rental_request r) {
    int n=change(r,"INSERT INTO rental_terms(id,version,start,end,rent,deposit,conditions) "
        "SELECT a.id,a.version+1," ARG("start") "," ARG("end") "," ARG("rent") "," ARG("deposit") ",coalesce(" ARG("conditions") ",'') "
        "FROM rental_agreement a JOIN rental_item i ON i.id=a.item "
        "WHERE a.id=?3 AND ?2 IN(a.owner,a.borrower) AND a.version=" VERSION
        " AND " RANGE " AND " MONEY("rent") " AND " MONEY("deposit")
        " AND (" OPTIONAL("conditions") " OR (" STR("conditions",0,240) "))"
        " AND (i.start IS NULL OR (i.start<=" ARG("start") " AND i.end>=" ARG("end") "))"
        " AND ((a.state='pending' AND " ARG("start") ">?4) OR (a.state='borrowing'"
        " AND NOT (a.returned OR a.received) AND " ARG("start") "=a.active_start"
        " AND " ARG("end") ">a.active_end AND " ARG("deposit") "=a.active_deposit"
        " AND coalesce(" ARG("conditions") ",'')=a.active_conditions))");
    if (n<=0) return n<0 ? INTERNAL : CONFLICT;
    return change(r,"UPDATE rental_order SET version=version+1 WHERE id=?3")==1 ? 0 : INTERNAL;
}

static uint16_t confirm(rental_request r) {
    int n=change(r,"UPDATE rental_terms SET owner_ok=rental_terms.owner_ok OR ?2=a.owner,borrower_ok=rental_terms.borrower_ok OR ?2=a.borrower "
        "FROM rental_agreement a WHERE rental_terms.id=a.id AND rental_terms.version=a.version AND a.id=?3 "
        "AND a.version=" VERSION " AND ?2 IN(a.owner,a.borrower) AND a.rent IS NOT NULL AND a.deposit IS NOT NULL "
        "AND a.end>a.start AND ((a.state='pending' AND a.start>?4) OR "
        "(a.state='borrowing' AND NOT (a.returned OR a.received) AND a.active_end<a.end AND a.end>?4))");
    if (n<=0) return n<0 ? INTERNAL : CONFLICT;

    /* A writer holds BEGIN IMMEDIATE from the first confirmation write through
       the overlap check, reservation, and receipt. A conflict rolls it all back. */
    n=change(r,"UPDATE rental_order SET active=version,state=CASE WHEN state='pending' THEN 'reserved' ELSE state END "
        "WHERE id=?3 AND EXISTS(SELECT 1 FROM rental_agreement a WHERE a.id=?3 AND a.owner_ok AND a.borrower_ok "
        "AND NOT EXISTS(SELECT 1 FROM rental_order other JOIN rental_terms t ON t.id=other.id AND t.version=other.active "
        "WHERE other.item=a.item AND other.id<>a.id AND other.state IN('reserved','borrowing') "
        "AND t.start<a.end AND t.end>a.start))");
    if (n<0) return INTERNAL;
    if (n) return 0;
    sqlite3_stmt *q=query(r.db,"SELECT owner_ok AND borrower_ok FROM rental_agreement WHERE id=?3",
                          r.json,r.length,r.actor,r.id);
    if (!q) return INTERNAL;
    int step=sqlite3_step(q);
    uint16_t status=step!=SQLITE_ROW ? INTERNAL : sqlite3_column_int(q,0) ? CONFLICT : 0;
    sqlite3_finalize(q);
    return status;
}

static uint16_t handoff(rental_request r,const char *action) {
    const char *sql;
    if (!strcmp(action,"cancel")) {
        sql="UPDATE rental_order SET state='cancelled' "
            "WHERE id=?3 AND state IN('pending','reserved') AND NOT (given OR taken)";
    } else if (!strcmp(action,"pickup")) {
        sql="UPDATE rental_order SET given=rental_order.given OR ?2=a.owner,taken=rental_order.taken OR ?2=a.borrower,"
            "state=CASE WHEN (rental_order.given OR ?2=a.owner) AND (rental_order.taken OR ?2=a.borrower) THEN 'borrowing' ELSE rental_order.state END "
            "FROM rental_agreement a WHERE rental_order.id=?3 AND a.id=?3 AND rental_order.state='reserved' "
            "AND NOT a.blocked AND a.active_start<=?4 "
            /* Only an already-started physical handoff may be acknowledged late. */
            "AND (a.active_end>?4 OR rental_order.given OR rental_order.taken) "
            "AND NOT EXISTS(SELECT 1 FROM rental_order other WHERE other.item=a.item AND other.id<>a.id "
            "AND other.state IN('reserved','borrowing') AND (other.given OR other.taken))";
    } else if (!strcmp(action,"return")) {
        sql="UPDATE rental_order SET received=rental_order.received OR ?2=a.owner,returned=rental_order.returned OR ?2=a.borrower,"
            "state=CASE WHEN (rental_order.received OR ?2=a.owner) AND (rental_order.returned OR ?2=a.borrower) THEN 'returned' ELSE rental_order.state END "
            "FROM rental_agreement a WHERE rental_order.id=?3 AND a.id=?3 AND rental_order.state='borrowing'";
    } else if (!strcmp(action,"note")) {
        sql="INSERT INTO rental_note(agreement,sender,body) SELECT ?3,?2," ARG("body") " WHERE " STR("body",1,350);
    } else return INVALID;
    int n=change(r,sql);
    if (n<0) return INTERNAL;
    if (!n) return CONFLICT;
    if (!strcmp(action,"cancel") && change(r,"INSERT INTO rental_note(agreement,sender,body) "
        "VALUES(?3,?2,'已取消预约，原时段已释放')")!=1) return INTERNAL;
    return 0;
}

static uint16_t write(rental_request r,const char *action,uint8_t *out,size_t *n) {
    uint16_t status;
    if (!strcmp(action,"publish")) {
        status=publish(&r);
        return status ? status : reply(r,"SELECT " ITEM_JSON " FROM rental_item i WHERE i.id=?3",out,n);
    }
    if (!strcmp(action,"request")) status=request(&r);
    else {
        sqlite3_stmt *q=query(r.db,"SELECT id FROM rental_agreement WHERE id=" ID " AND ?2 IN(owner,borrower)",
                              r.json,r.length,r.actor,0);
        if (!q) return INTERNAL;
        int rc=sqlite3_step(q);
        if (rc==SQLITE_ROW) r.id=sqlite3_column_int64(q,0);
        sqlite3_finalize(q);
        if (rc!=SQLITE_ROW) return rc==SQLITE_DONE ? FORBIDDEN : INTERNAL;
        if (!strcmp(action,"revise")) status=revise(r);
        else if (!strcmp(action,"confirm")) status=confirm(r);
        else status=handoff(r,action);
    }
    return status ? status : reply(r,"SELECT " ORDER_JSON " FROM rental_agreement WHERE id=?3",out,n);
}

uint16_t campus_rental(sqlite3 *db,uint32_t user,const mcm_header *h,const uint8_t *p,uint8_t *out,size_t *n) {
    if (!h->payload_length || h->payload_length>2048 || memchr(p,0,h->payload_length)) return INVALID;
    rental_request r={db,(const char *)p,h->payload_length,user,0};
    char action[16];
    int mutation=h->message_type==MCM_MSG_RENTAL_WRITE;
    sqlite3_stmt *q=query(db,"SELECT " ARG("action") " WHERE CASE WHEN json_valid(?1) THEN "
        "json_type(?1)='object' AND " STR("action",1,15)
        " AND (NOT ?2 OR (" STR("nonce",32,32) " AND " ARG("nonce") " NOT GLOB '*[^0-9a-f]*')) ELSE 0 END",
        r.json,r.length,(uint32_t)mutation,0);
    if (!q) return INTERNAL;
    int rc=sqlite3_step(q);
    if (rc==SQLITE_ROW) strcpy(action,(const char *)sqlite3_column_text(q,0));
    sqlite3_finalize(q);
    if (rc!=SQLITE_ROW) return rc==SQLITE_DONE ? INVALID : INTERNAL;
    if (!mutation) return list(r,action,out,n);
    if (sqlite3_exec(db,"BEGIN IMMEDIATE",NULL,NULL,NULL)!=SQLITE_OK) return INTERNAL;
    uint16_t status=reply(r,"SELECT CASE WHEN payload=?1 THEN result ELSE '!' END "
        "FROM rental_receipt WHERE actor=?2 AND nonce=" ARG("nonce"),out,n);
    if (!status && *n==1 && out[0]=='!') status=CONFLICT;
    if (status==MCM_STATUS_NOT_FOUND) {
        status=write(r,action,out,n);
        if (!status) {
            q=query(db,"INSERT INTO rental_receipt(actor,nonce,payload,result) VALUES(?2," ARG("nonce") ",?1,?3)",
                    r.json,r.length,user,0);
            if (q) sqlite3_bind_text(q,3,(const char *)out,(int)*n,SQLITE_STATIC);
            if (!q || sqlite3_step(q)!=SQLITE_DONE) status=INTERNAL;
            sqlite3_finalize(q);
        }
    }
    if (!status && sqlite3_exec(db,"COMMIT",NULL,NULL,NULL)==SQLITE_OK) return 0;
    sqlite3_exec(db,"ROLLBACK",NULL,NULL,NULL);
    return status ? status : INTERNAL;
}
