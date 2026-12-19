#include "campus_media_checks.h"
#include "campus_media.h"
#include "enhanced.h"
#include <string.h>

static uint32_t u32(const uint8_t *p) {
    return (uint32_t)p[0]<<24 | (uint32_t)p[1]<<16 | (uint32_t)p[2]<<8 | p[3];
}
static sqlite3_stmt *stmt(sqlite3 *db,const char *sql) {
    sqlite3_stmt *q=NULL;
    return sqlite3_prepare_v2(db,sql,-1,&q,NULL)==SQLITE_OK ? q : NULL;
}
static int finish(sqlite3_stmt *q) {
    int rc=sqlite3_step(q);
    sqlite3_finalize(q);
    return rc==SQLITE_DONE ? 0 : -1;
}
static int valid_ref(const uint8_t *ref) {
    return !ref[32] && !memchr(ref,0,32) && strspn((const char *)ref,"0123456789abcdef")==32;
}

int campus_checks_schema(sqlite3 *db) {
    const char *sql=
        "CREATE TABLE IF NOT EXISTS media_characteristics_ticket(token BLOB PRIMARY KEY REFERENCES media_ticket(token) ON DELETE CASCADE,"
        "sha TEXT NOT NULL,duration_ms INTEGER NOT NULL);"
        "CREATE TABLE IF NOT EXISTS media_characteristics(ref TEXT PRIMARY KEY REFERENCES media_asset(ref) ON DELETE CASCADE,"
        "sha TEXT NOT NULL,duration_ms INTEGER NOT NULL);"
        "CREATE TABLE IF NOT EXISTS media_declaration(ref TEXT PRIMARY KEY REFERENCES media_asset(ref),declaration TEXT NOT NULL);"
        "CREATE TABLE IF NOT EXISTS media_report_ticket(token BLOB PRIMARY KEY,ref TEXT NOT NULL,sha TEXT NOT NULL,"
        "kind TEXT NOT NULL,run INTEGER NOT NULL,expires INTEGER NOT NULL);"
        "CREATE TABLE IF NOT EXISTS media_report_duration_ticket(token BLOB PRIMARY KEY REFERENCES media_report_ticket(token) "
        "ON DELETE CASCADE,duration_ms INTEGER NOT NULL);"
        "CREATE TABLE IF NOT EXISTS media_version(ref TEXT PRIMARY KEY REFERENCES media_asset(ref) ON DELETE CASCADE,"
        "sha TEXT NOT NULL,source_run INTEGER,detection_run INTEGER);"
        "CREATE VIEW IF NOT EXISTS current_media_check AS SELECT a.ref,a.item,d.declaration,coalesce(f.sha,v.sha) AS sha,v.source_run,v.detection_run "
        "FROM media_asset a LEFT JOIN media_characteristics f ON a.ref=f.ref LEFT JOIN media_version v ON a.ref=v.ref LEFT JOIN media_declaration d ON a.ref=d.ref;"
        "CREATE TABLE IF NOT EXISTS frozen_media_check(trade INTEGER NOT NULL,ref TEXT NOT NULL,declaration TEXT,sha TEXT,"
        "source_run INTEGER,detection_run INTEGER,PRIMARY KEY(trade,ref));"
        "CREATE TABLE IF NOT EXISTS media_event(id INTEGER PRIMARY KEY REFERENCES message(id),thread INTEGER NOT NULL,"
        "actor INTEGER NOT NULL,nonce BLOB NOT NULL,payload BLOB NOT NULL,kind TEXT NOT NULL,ref TEXT NOT NULL,"
        "request INTEGER,code TEXT,note TEXT NOT NULL,ms INTEGER,attachment TEXT,source_run INTEGER,detection_run INTEGER,"
        "UNIQUE(actor,nonce));"
        "CREATE INDEX IF NOT EXISTS media_event_thread ON media_event(thread,id);"
        "CREATE VIEW IF NOT EXISTS media_event_public_v2 AS SELECT e.id,e.thread,json_object("
        "'id',e.id,'kind',e.kind,'ref',e.ref,'request_id',e.request,'note',e.note,"
        "'seconds',e.ms/1000.0,'attachment_ref',e.attachment,'message_id',e.id,'sender_id',e.actor,"
        "'source_run',e.source_run,'detection_run',e.detection_run) AS event FROM media_event e;";
    return sqlite3_exec(db,sql,NULL,NULL,NULL)==SQLITE_OK ? 0 : -1;
}

int campus_declared(size_t length) { return length==427 || length==431; }

int campus_declarations_valid(const uint8_t *p,size_t len) {
    if (!campus_declared(len) || !p[324] || p[324]>3) return 0;
    for (size_t i=0;i<3;i++) {
        unsigned d=p[len-3+i];
        if (i<p[324] ? (d<1 || d>3) : d!=0) return 0;
    }
    return 1;
}
int campus_bind_declarations(sqlite3 *db,const uint8_t *p,size_t len) {
    if (!campus_declared(len)) return 0;
    if(!campus_declarations_valid(p,len)) return -1;
    const char *labels[]={NULL,"actual","illustration","ai"};
    sqlite3_stmt *q=stmt(db,"INSERT INTO media_declaration VALUES(?,?)");
    if(!q) return -1;
    for(size_t i=0;i<p[324];i++) {
        sqlite3_bind_text(q,1,(const char *)p+325+33*i,32,SQLITE_STATIC);
        sqlite3_bind_text(q,2,labels[p[len-3+i]],-1,SQLITE_STATIC);
        if(sqlite3_step(q)!=SQLITE_DONE) {sqlite3_finalize(q);return -1;}
        sqlite3_reset(q);
    }
    sqlite3_finalize(q);
    return 0;
}
int campus_freeze_checks(sqlite3 *db,uint32_t trade,uint32_t item) {
    sqlite3_stmt *q=stmt(db,"INSERT INTO frozen_media_check SELECT ?,ref,declaration,sha,source_run,detection_run "
                            "FROM current_media_check WHERE item=?");
    sqlite3_bind_int64(q,1,trade);sqlite3_bind_int64(q,2,item);
    return finish(q);
}

/* Only the protected local ticket table supplies the identity and digest of a completed report. */
static uint16_t commit_report(sqlite3 *db,const uint8_t *token) {
    sqlite3_stmt *q=stmt(db,"INSERT OR IGNORE INTO media_characteristics(ref,sha,duration_ms) "
        "SELECT t.ref,t.sha,d.duration_ms FROM media_report_ticket t JOIN media_report_duration_ticket d ON t.token=d.token "
        "JOIN media_verified a ON a.ref=t.ref WHERE t.token=? AND t.expires>unixepoch()");
    sqlite3_bind_blob(q,1,token,16,SQLITE_STATIC);
    if(finish(q)<0) return MCM_STATUS_INTERNAL_ERROR;
    q=stmt(db,"INSERT INTO media_version(ref,sha,source_run,detection_run) "
        "SELECT t.ref,t.sha,CASE WHEN kind='source' THEN run END,CASE WHEN kind='detection' THEN run END "
        "FROM media_report_ticket t JOIN media_verified a ON a.ref=t.ref LEFT JOIN media_characteristics f ON f.ref=a.ref WHERE token=? AND expires>unixepoch() AND (f.sha IS NULL OR t.sha=f.sha) "
        "ON CONFLICT(ref) DO UPDATE SET source_run=nullif(max(coalesce(source_run,0),coalesce(excluded.source_run,0)),0),"
        "detection_run=nullif(max(coalesce(detection_run,0),coalesce(excluded.detection_run,0)),0) WHERE sha=excluded.sha");
    sqlite3_bind_blob(q,1,token,16,SQLITE_STATIC);
    if(finish(q)<0) return MCM_STATUS_INTERNAL_ERROR;
    if(!sqlite3_changes(db)) return MCM_STATUS_FORBIDDEN;
    q=stmt(db,"DELETE FROM media_report_ticket WHERE token=?");
    sqlite3_bind_blob(q,1,token,16,SQLITE_STATIC);
    return finish(q)<0 ? MCM_STATUS_INTERNAL_ERROR : 0;
}
static uint16_t json_row(sqlite3_stmt *q,uint8_t *out,size_t *len) {
    int rc=sqlite3_step(q);
    uint16_t status=rc==SQLITE_DONE ? MCM_STATUS_NOT_FOUND : MCM_STATUS_INTERNAL_ERROR;
    if(rc==SQLITE_ROW) {
        int size=sqlite3_column_bytes(q,0);
        const unsigned char *json=sqlite3_column_text(q,0);
        if(json && size>0 && size<=(int)MCM_MAX_PAYLOAD_SIZE) {
            memcpy(out,json,(size_t)size);*len=(size_t)size;status=0;
        }
    }
    sqlite3_finalize(q);return status;
}
#define VERSION_FIELDS "'ref',ref,'declaration',declaration,'sha256',sha,'source_run',source_run,'detection_run',detection_run"
static uint16_t versions(sqlite3 *db,uint32_t user,const uint8_t *p,uint8_t *out,size_t *len) {
    uint16_t status=campus_media_access(db,user,(const char *)p,u32(p+33));
    if(status) return status;
    sqlite3_stmt *q=stmt(db,"SELECT json_object(" VERSION_FIELDS ") FROM current_media_check WHERE ref=?");
    sqlite3_bind_text(q,1,(const char *)p,32,SQLITE_STATIC);
    return json_row(q,out,len);
}
static uint16_t order_checks(sqlite3 *db,uint32_t user,uint32_t trade,uint8_t *out,size_t *len) {
    sqlite3_stmt *q=stmt(db,"SELECT (SELECT json_group_array(json_object(" VERSION_FIELDS ")) "
        "FROM frozen_media_check WHERE trade=t.id) FROM order_terms t JOIN conversation c ON c.id=t.thread "
        "WHERE t.id=? AND ? IN(c.seller,c.buyer)");
    sqlite3_bind_int64(q,1,trade);sqlite3_bind_int64(q,2,user);
    return json_row(q,out,len);
}
static uint16_t event_page(sqlite3 *db,uint32_t actor,const uint8_t *p,uint8_t *out,size_t *len) {
    sqlite3_stmt *q=stmt(db,"SELECT json_object('item_id',item,'images',(SELECT json_group_array(ref) FROM media_asset WHERE item=c.item),"
        "'events',(SELECT json_group_array(json(event)) FROM (SELECT event FROM media_event_public_v2 d "
        "WHERE d.thread=c.id AND d.id>?3 ORDER BY d.id LIMIT 2))) FROM conversation c WHERE id=?1 AND ?2 IN(seller,buyer)");
    sqlite3_bind_int64(q,1,u32(p));sqlite3_bind_int64(q,2,actor);sqlite3_bind_int64(q,3,u32(p+4));
    uint16_t status=json_row(q,out,len);
    return status==MCM_STATUS_NOT_FOUND ? MCM_STATUS_FORBIDDEN : status;
}

static uint16_t event_receipt(sqlite3 *db,uint32_t user,const uint8_t *p,uint8_t *out,size_t *len) {
    sqlite3_stmt *q=stmt(db,"SELECT payload,d.event FROM media_event e JOIN media_event_public_v2 d ON d.id=e.id "
                             "WHERE e.actor=? AND e.nonce=?");
    sqlite3_bind_int64(q,1,user);sqlite3_bind_blob(q,2,p+4,16,SQLITE_STATIC);
    int rc=sqlite3_step(q);
    if(rc==SQLITE_ROW){
        int same=sqlite3_column_bytes(q,0)==351 && !memcmp(sqlite3_column_blob(q,0),p,351);
        if(same){
            *len=(size_t)sqlite3_column_bytes(q,1);
            memcpy(out,sqlite3_column_text(q,1),*len);
        }
        sqlite3_finalize(q);return same ? 0 : MCM_STATUS_CONFLICT;
    }
    sqlite3_finalize(q);
    return rc==SQLITE_DONE ? MCM_STATUS_NOT_FOUND : MCM_STATUS_INTERNAL_ERROR;

}
/* Layout is thread, nonce, action, request id, milliseconds, original ref, new ref, note.
 * First locate the immutable receipt; an old successful upload may since be unavailable. */
static uint16_t event_write(market_store *s,uint32_t user,const mcm_header *h,const uint8_t *p,uint8_t *out,size_t *len) {
    sqlite3 *db=s->runtime->db;
    const uint8_t *ref=p+29,*attachment=p+62,*note=p+95;
    uint32_t thread=u32(p), request=u32(p+21), ms=u32(p+25);
    unsigned kind=p[20];
    const uint8_t zero[33]={0};
    if(!thread || !memcmp(p+4,zero,16) || kind<1 || kind>4 || !valid_ref(ref) ||
       (kind==2 ? (!request || !valid_ref(attachment)) : (request || memcmp(attachment,zero,33))) ||
       (ms!=UINT32_MAX && (kind!=1 || ms>30000)) || !mcm_valid_optional_text(note,256) ||
       (kind!=2 && !mcm_nonblank_single_line(note,256))) return MCM_STATUS_INVALID_MESSAGE;

    uint16_t receipt=event_receipt(db,user,p,out,len);
    if(receipt!=MCM_STATUS_NOT_FOUND) return receipt;
    sqlite3_stmt *q;
    int rc;
    uint8_t wire[276]={0},reply[MCM_MAX_FRAME_SIZE],cursor[8]={0},mid[4];
    size_t size=0;
    memcpy(cursor,p,4);
    mcm_header nested=*h;
    nested.message_type=MCM_MSG_THREAD_TERMS;nested.payload_length=8;
    uint16_t status=deal_dispatch(s,user,&nested,cursor,reply,sizeof reply,&size);
    if(status) return status;
    const uint8_t *terms=reply+MCM_HEADER_SIZE;
    uint32_t seller=u32(terms+4),buyer=u32(terms+8),state=u32(terms+28);
    if(user!=(kind==1 ? buyer : seller)) return MCM_STATUS_FORBIDDEN;
    if(terms[21]!=MCM_OFFER_INQUIRY && terms[21]!=MCM_OFFER_PENDING &&
       state!=MCM_TRADE_RESERVED && state!=MCM_TRADE_COMPLETED) return MCM_STATUS_INVALID_STATE;

    q=stmt(db,"SELECT 1 FROM conversation c JOIN media_asset a ON a.item=c.item WHERE c.id=? AND a.ref=? "
              "AND (?=0 OR EXISTS(SELECT 1 FROM media_event WHERE id=? AND thread=c.id AND ref=a.ref AND kind='request'))");
    sqlite3_bind_int64(q,1,thread);sqlite3_bind_text(q,2,(const char *)ref,32,SQLITE_STATIC);
    sqlite3_bind_int64(q,3,request);sqlite3_bind_int64(q,4,request);
    rc=sqlite3_step(q);sqlite3_finalize(q);
    if(rc!=SQLITE_ROW) return rc==SQLITE_DONE ? MCM_STATUS_FORBIDDEN : MCM_STATUS_INTERNAL_ERROR;
    if(ms!=UINT32_MAX){
        q=stmt(db,"SELECT 1 FROM media_characteristics WHERE ref=? AND duration_ms>0 AND duration_ms>=?");
        sqlite3_bind_text(q,1,(const char *)ref,32,SQLITE_STATIC);sqlite3_bind_int64(q,2,ms);
        rc=sqlite3_step(q);sqlite3_finalize(q);
        if(rc!=SQLITE_ROW) return rc==SQLITE_DONE ? MCM_STATUS_INVALID_MESSAGE : MCM_STATUS_INTERNAL_ERROR;
    }
    q=stmt(db,"SELECT 1 FROM message WHERE thread=? AND sender=? AND nonce=?");
    sqlite3_bind_int64(q,1,thread);sqlite3_bind_int64(q,2,user);sqlite3_bind_blob(q,3,p+4,16,SQLITE_STATIC);
    rc=sqlite3_step(q);sqlite3_finalize(q);
    if(rc!=SQLITE_DONE) return rc==SQLITE_ROW ? MCM_STATUS_CONFLICT : MCM_STATUS_INTERNAL_ERROR;

    memcpy(wire,p,20);
    if(kind==2){
        wire[20]=1;memcpy(wire+21,attachment,32);
        status=campus_media_ready(db,user,(const char *)attachment);
        if(status) return status;
    }else memcpy(wire+20,note,256);
    status=campus_insert_message(db,user,user==buyer?seller:buyer,wire,note,mid);
    if(status) return status;
    const char *kinds[]={NULL,"request","response","explain","dispute"};
    q=stmt(db,"INSERT INTO media_event SELECT ?1,?2,?3,?4,?5,?6,ref,nullif(?7,0),"
              "NULL,?8,?9,nullif(?10,''),source_run,detection_run "
              "FROM current_media_check WHERE ref=?11");
    sqlite3_bind_int64(q,1,u32(mid));sqlite3_bind_int64(q,2,thread);sqlite3_bind_int64(q,3,user);
    sqlite3_bind_blob(q,4,p+4,16,SQLITE_STATIC);sqlite3_bind_blob(q,5,p,351,SQLITE_STATIC);
    sqlite3_bind_text(q,6,kinds[kind],-1,SQLITE_STATIC);sqlite3_bind_int64(q,7,request);
    sqlite3_bind_text(q,8,(const char *)note,-1,SQLITE_STATIC);
    if(ms!=UINT32_MAX) sqlite3_bind_int64(q,9,ms);
    sqlite3_bind_text(q,10,(const char *)attachment,-1,SQLITE_STATIC);
    sqlite3_bind_text(q,11,(const char *)ref,32,SQLITE_STATIC);
    if(finish(q)<0 || sqlite3_changes(db)!=1) return MCM_STATUS_INTERNAL_ERROR;
    q=stmt(db,"SELECT event FROM media_event_public_v2 WHERE id=?");
    sqlite3_bind_int64(q,1,u32(mid));
    return json_row(q,out,len);
}
uint16_t campus_checks(market_store *s,uint32_t user,const mcm_header *h,const uint8_t *p,uint8_t *out,size_t *len) {
    sqlite3 *db=s->runtime->db;
    unsigned type=h->message_type;
    size_t size=h->payload_length;
    if(type==MCM_MSG_RETAKE_RECEIPT)
        return size==351 ? event_receipt(db,user,p,out,len) : MCM_STATUS_INVALID_MESSAGE;
    if(type==MCM_MSG_REPORT_VERSIONS)
        return size==37 && valid_ref(p) ? versions(db,user,p,out,len) : MCM_STATUS_INVALID_MESSAGE;
    if(type==MCM_MSG_ORDER_REPORTS)
        return size==4 ? order_checks(db,user,u32(p),out,len) : MCM_STATUS_INVALID_MESSAGE;
    if(type==MCM_MSG_RETAKE_LIST)
        return size==8 ? event_page(db,user,p,out,len) : MCM_STATUS_INVALID_MESSAGE;
    if(!((type==MCM_MSG_REPORT_COMMIT && size==16 && !user) || (type==MCM_MSG_RETAKE_WRITE && size==351 && user)))
        return MCM_STATUS_INVALID_MESSAGE;
    if(sqlite3_exec(db,"BEGIN IMMEDIATE",NULL,NULL,NULL)!=SQLITE_OK) return MCM_STATUS_INTERNAL_ERROR;
    uint16_t status=type==MCM_MSG_REPORT_COMMIT ? commit_report(db,p) : event_write(s,user,h,p,out,len);
    if(!status || status==MCM_STATUS_CONTACT_COOLDOWN){
        if(sqlite3_exec(db,"COMMIT",NULL,NULL,NULL)==SQLITE_OK) return status;
        status=MCM_STATUS_INTERNAL_ERROR;
    }
    sqlite3_exec(db,"ROLLBACK",NULL,NULL,NULL);return status;
}
