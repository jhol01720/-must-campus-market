#include "campus_media.h"
#include "campus_incidents.h"
#include <string.h>
#include <stdlib.h>

static sqlite3_stmt *statement(sqlite3 *db,const char *sql) {
    sqlite3_stmt *q=NULL;
    if(sqlite3_prepare_v2(db,sql,-1,&q,NULL)!=SQLITE_OK) return NULL;
    return q;
}

int campus_media_schema(sqlite3 *db) {
    return sqlite3_exec(db,
        "CREATE TABLE IF NOT EXISTS media_asset(ref TEXT PRIMARY KEY,owner INTEGER NOT NULL,item INTEGER);"
        "CREATE TABLE IF NOT EXISTS archived_listing_media(ref TEXT PRIMARY KEY REFERENCES media_asset(ref),item INTEGER NOT NULL);"
        "CREATE TABLE IF NOT EXISTS media_verified(ref TEXT PRIMARY KEY REFERENCES media_asset(ref) ON DELETE CASCADE);"
        "CREATE TABLE IF NOT EXISTS media_birth(ref TEXT PRIMARY KEY REFERENCES media_asset(ref) ON DELETE CASCADE,created INTEGER NOT NULL);"
        "CREATE TABLE IF NOT EXISTS media_retired(ref TEXT PRIMARY KEY);"
        "CREATE TABLE IF NOT EXISTS media_ticket(token BLOB PRIMARY KEY,kind INTEGER NOT NULL,ref TEXT NOT NULL,owner INTEGER NOT NULL,expires INTEGER NOT NULL);"
        "CREATE TRIGGER IF NOT EXISTS media_retired_guard BEFORE INSERT ON media_asset WHEN EXISTS(SELECT 1 FROM media_retired WHERE ref=NEW.ref) "
        "BEGIN SELECT RAISE(ABORT,'retired ref'); END;"
        "CREATE TRIGGER IF NOT EXISTS media_newborn AFTER INSERT ON media_asset BEGIN INSERT OR IGNORE INTO media_birth VALUES(NEW.ref,unixepoch()); END;"
        "CREATE TRIGGER IF NOT EXISTS media_retire AFTER DELETE ON media_asset BEGIN INSERT OR IGNORE INTO media_retired VALUES(OLD.ref); END;"
        "INSERT OR IGNORE INTO media_birth SELECT ref,unixepoch() FROM media_asset;"
        "CREATE TABLE IF NOT EXISTS message_media(ref TEXT PRIMARY KEY REFERENCES media_asset(ref),"
        "message INTEGER NOT NULL UNIQUE REFERENCES message(id),thread INTEGER NOT NULL REFERENCES conversation(id));",
        NULL,NULL,NULL)==SQLITE_OK ? 0 : -1;
}

uint16_t campus_media_available(sqlite3 *db,const char *ref) {
    sqlite3_stmt *q=statement(db,"SELECT EXISTS(SELECT 1 FROM archived_listing_media WHERE ref=?1) OR EXISTS(SELECT 1 FROM message_media WHERE ref=?1)"
        " OR EXISTS(SELECT 1 FROM incident_media WHERE ref=?1)"
        " OR EXISTS(SELECT 1 FROM rental_item WHERE photo=?1)");
    if(!q) return MCM_STATUS_INTERNAL_ERROR;
    sqlite3_bind_text(q,1,ref,-1,SQLITE_STATIC);
    uint16_t status=MCM_STATUS_INTERNAL_ERROR;
    if(sqlite3_step(q)==SQLITE_ROW) status=sqlite3_column_int(q,0) ? MCM_STATUS_INVALID_STATE : 0;
    sqlite3_finalize(q);
    return status;
}

/* Keep the relational projection in the existing snapshot/publication transaction. */
int campus_media_sync(sqlite3 *db,const market_store *before,const market_store *after) {
    const mcm_enhanced *e=&after->enhanced;
    if(before && before->enhanced.image_count==e->image_count &&
        !memcmp(before->enhanced.images,e->images,e->image_count*sizeof(*e->images))) return 0;
    sqlite3_stmt *q=statement(db,"INSERT INTO media_asset(ref,owner,item) VALUES(?,?,nullif(?,0)) "
        "ON CONFLICT(ref) DO UPDATE SET item=excluded.item");
    if(!q) return -1;
    for(size_t i=0;i<e->image_count;i++){
        const mcm_image_ref *r=&e->images[i];
        if(before && i<before->enhanced.image_count && !memcmp(r,&before->enhanced.images[i],sizeof *r)) continue;
        if(before && r->item_id){
            size_t j=0;
            while(j<before->enhanced.image_count && strcmp(before->enhanced.images[j].ref,r->ref)) j++;
            if((j==before->enhanced.image_count || !before->enhanced.images[j].item_id) && campus_media_available(db,r->ref)){
                sqlite3_finalize(q); return -1;
            }
        }
        sqlite3_bind_text(q,1,r->ref,-1,SQLITE_STATIC);
        sqlite3_bind_int64(q,2,r->user_id);
        sqlite3_bind_int64(q,3,r->item_id);
        if(sqlite3_step(q)!=SQLITE_DONE){ sqlite3_finalize(q); return -1; }
        sqlite3_reset(q);
    }
    sqlite3_finalize(q);
    if(!before || before->enhanced.image_count<=e->image_count) return 0;
    for(size_t i=0;i<before->enhanced.image_count;i++){
        const char *ref=before->enhanced.images[i].ref;
        size_t j=0;
        while(j<e->image_count && strcmp(ref,e->images[j].ref)) j++;
        if(j==e->image_count){
            q=statement(db,"DELETE FROM media_asset WHERE ref=? AND item IS NULL");
            if(!q) return -1;
            sqlite3_bind_text(q,1,ref,-1,SQLITE_STATIC);
            int rc=sqlite3_step(q);
            sqlite3_finalize(q);
            if(rc!=SQLITE_DONE || sqlite3_changes(db)!=1) return -1;
        }
    }
    return 0;
}

uint16_t campus_media_access(sqlite3 *db,uint32_t user,const char *ref,uint32_t case_id) {
    if(case_id) return campus_evidence_media_access(db,user,ref,case_id);
    sqlite3_stmt *q=statement(db,
        "SELECT a.owner=?2 OR EXISTS(SELECT 1 FROM catalog WHERE id=a.item AND state IN(1,2))"
        " OR EXISTS(SELECT 1 FROM frozen_media_check f JOIN order_terms t ON t.id=f.trade JOIN conversation c ON c.id=t.thread WHERE f.ref=a.ref AND ?2 IN(c.seller,c.buyer)) OR EXISTS(SELECT 1 FROM rental_item WHERE photo=a.ref)"
        " OR EXISTS(SELECT 1 FROM message_media m JOIN conversation c ON c.id=m.thread "
        "WHERE m.ref=a.ref AND ?2 IN(c.seller,c.buyer))"
        " OR EXISTS(SELECT 1 FROM order_terms t JOIN conversation c ON c.id=t.thread "
        "WHERE c.item=a.item AND ?2 IN(c.seller,c.buyer)) FROM media_asset a WHERE a.ref=?1");
    if(!q) return MCM_STATUS_INTERNAL_ERROR;
    sqlite3_bind_text(q,1,ref,-1,SQLITE_STATIC); sqlite3_bind_int64(q,2,user);
    int rc=sqlite3_step(q);
    uint16_t status=rc==SQLITE_DONE ? MCM_STATUS_NOT_FOUND : MCM_STATUS_INTERNAL_ERROR;
    if(rc==SQLITE_ROW) status=sqlite3_column_int(q,0) ? 0 : MCM_STATUS_FORBIDDEN;
    sqlite3_finalize(q);
    return status;
}

uint16_t campus_media_bind_message(sqlite3 *db,uint32_t user,uint32_t thread,uint32_t mid,const char *ref) {
    uint16_t status=campus_media_available(db,ref);
    if(status) return status;
    sqlite3_stmt *q=statement(db,"INSERT INTO message_media(ref,message,thread) "
        "SELECT ref,?2,?3 FROM media_asset WHERE ref=?1 AND owner=?4 AND item IS NULL");
    if(!q) return MCM_STATUS_INTERNAL_ERROR;
    sqlite3_bind_text(q,1,ref,-1,SQLITE_STATIC);
    sqlite3_bind_int64(q,2,mid); sqlite3_bind_int64(q,3,thread); sqlite3_bind_int64(q,4,user);
    int rc=sqlite3_step(q);
    sqlite3_finalize(q);
    return rc!=SQLITE_DONE ? MCM_STATUS_INTERNAL_ERROR : sqlite3_changes(db)==1 ? 0 : MCM_STATUS_FORBIDDEN;
}

uint16_t campus_media_cite(sqlite3 *db,uint32_t user,uint32_t trade,uint32_t item,
                           uint32_t case_id,uint32_t event,const char *ref) {
    sqlite3_stmt *q=statement(db,
        "INSERT INTO incident_media(event_id,ref) SELECT ?5,a.ref FROM media_asset a "
        "LEFT JOIN message_media m ON m.ref=a.ref WHERE a.ref=?1 AND ("
        "a.item=?4 OR (a.item IS NULL AND m.thread IS NULL AND a.owner=?2 AND EXISTS(SELECT 1 FROM media_verified v WHERE v.ref=a.ref) AND NOT EXISTS("
        " SELECT 1 FROM incident_media im JOIN incident_event ie ON ie.id=im.event_id WHERE im.ref=a.ref AND ie.case_id<>?6))"
        " OR (m.thread IN (SELECT thread FROM order_terms WHERE id=?3 UNION SELECT thread FROM incident WHERE id=?6 AND thread>0) AND EXISTS("
        " SELECT 1 FROM conversation c WHERE c.id=m.thread AND ?2 IN(c.buyer,c.seller))))");
    if(!q) return MCM_STATUS_INTERNAL_ERROR;
    sqlite3_bind_text(q,1,ref,-1,SQLITE_STATIC);
    sqlite3_bind_int64(q,2,user); sqlite3_bind_int64(q,3,trade); sqlite3_bind_int64(q,4,item);
    sqlite3_bind_int64(q,5,event); sqlite3_bind_int64(q,6,case_id);
    int rc=sqlite3_step(q);
    sqlite3_finalize(q);
    return rc!=SQLITE_DONE ? MCM_STATUS_INTERNAL_ERROR : sqlite3_changes(db)==1 ? 0 : MCM_STATUS_FORBIDDEN;
}

uint16_t campus_media_ready(sqlite3 *db,uint32_t user,const char *ref) {
    sqlite3_stmt *q=statement(db,"SELECT a.owner FROM media_asset a JOIN media_verified v ON v.ref=a.ref WHERE a.ref=?");
    if(!q) return MCM_STATUS_INTERNAL_ERROR;
    sqlite3_bind_text(q,1,ref,32,SQLITE_STATIC);
    int rc=sqlite3_step(q);
    uint16_t status=rc==SQLITE_DONE ? MCM_STATUS_FORBIDDEN : MCM_STATUS_INTERNAL_ERROR;
    if(rc==SQLITE_ROW) status=(uint32_t)sqlite3_column_int64(q,0)==user ? 0 : MCM_STATUS_FORBIDDEN;
    sqlite3_finalize(q);
    return status;
}

static int ref_write(sqlite3 *db,const char *sql,const char *ref) {
    sqlite3_stmt *q=statement(db,sql);
    if(!q) return -1;
    sqlite3_bind_text(q,1,ref,32,SQLITE_STATIC);
    int rc=sqlite3_step(q);
    sqlite3_finalize(q);
    return rc==SQLITE_DONE ? 0 : -1;
}

static uint16_t collectible(sqlite3 *db,const char *ref,int *collect) {
    sqlite3_stmt *q=statement(db,"SELECT EXISTS(SELECT 1 FROM media_asset WHERE ref=?1 AND item IS NOT NULL) "
        "OR EXISTS(SELECT 1 FROM message_media WHERE ref=?1) OR EXISTS(SELECT 1 FROM incident_media WHERE ref=?1) "
        "OR EXISTS(SELECT 1 FROM rental_item WHERE photo=?1) "
        "OR EXISTS(SELECT 1 FROM archived_listing_media WHERE ref=?1) OR EXISTS(SELECT 1 FROM (SELECT body FROM catalog UNION ALL SELECT body FROM order_terms) "
        "WHERE CAST(?1 AS BLOB) IN(substr(body,338,32),substr(body,371,32),substr(body,404,32)))");
    if(!q) return MCM_STATUS_INTERNAL_ERROR;
    sqlite3_bind_text(q,1,ref,32,SQLITE_STATIC);
    int rc=sqlite3_step(q);
    if(rc==SQLITE_ROW) *collect=!sqlite3_column_int(q,0);
    sqlite3_finalize(q);
    return rc==SQLITE_ROW ? 0 : MCM_STATUS_INTERNAL_ERROR;
}

/* A bearer capability is scoped to one ref, one action, and (for uploads) one authenticated owner.
 * It is minted only by the gateway in the protected local database, never by a client-facing API. */
uint16_t campus_media_service(market_store *s,uint32_t user,const mcm_header *h,const uint8_t *p,
                              uint8_t *body,size_t *length) {
    if(h->payload_length!=16) return MCM_STATUS_INVALID_MESSAGE;
    sqlite3 *db=s->runtime->db;
    int registering=h->message_type==MCM_MSG_MEDIA_VERIFIED;
    if((registering && !user) || (!registering && user)) return MCM_STATUS_FORBIDDEN;
    if(sqlite3_exec(db,"BEGIN IMMEDIATE",NULL,NULL,NULL)!=SQLITE_OK) return MCM_STATUS_INTERNAL_ERROR;
    uint16_t status=MCM_STATUS_INTERNAL_ERROR;
    char ref[33]={0},sha[65]={0};
    int duration=0;
    market_store *next=NULL;
    sqlite3_stmt *q=statement(db,"SELECT sha,duration_ms FROM media_characteristics_ticket WHERE token=?");
    if(!q) goto done;
    sqlite3_bind_blob(q,1,p,16,SQLITE_STATIC);
    int detail=sqlite3_step(q);
    if(detail==SQLITE_ROW && sqlite3_column_bytes(q,0)==64){
        memcpy(sha,sqlite3_column_text(q,0),64);
        duration=sqlite3_column_int(q,1);
    }
    sqlite3_finalize(q);
    if(detail!=SQLITE_ROW && detail!=SQLITE_DONE) goto done;
    q=statement(db,"DELETE FROM media_ticket WHERE token=?1 AND kind=?2 AND owner=?3 AND expires>unixepoch() RETURNING ref");
    if(!q) goto done;
    sqlite3_bind_blob(q,1,p,16,SQLITE_STATIC); sqlite3_bind_int(q,2,h->message_type); sqlite3_bind_int64(q,3,user);
    if(sqlite3_step(q)!=SQLITE_ROW || sqlite3_column_bytes(q,0)!=32){
        sqlite3_finalize(q); status=MCM_STATUS_FORBIDDEN; goto done;
    }
    memcpy(ref,sqlite3_column_text(q,0),32);
    if(sqlite3_step(q)!=SQLITE_DONE){sqlite3_finalize(q);goto done;}
    sqlite3_finalize(q);
    if(!registering){
        int allowed=0;
        status=collectible(db,ref,&allowed);
        if(status) goto done;
        *length=1; body[0]=(uint8_t)allowed;
        if(!allowed) goto done;
        q=statement(db,"SELECT owner FROM media_asset WHERE ref=?1");
        if(!q){status=MCM_STATUS_INTERNAL_ERROR; goto done;}
        sqlite3_bind_text(q,1,ref,32,SQLITE_STATIC);
        int rc=sqlite3_step(q);
        if(rc==SQLITE_ROW) user=(uint32_t)sqlite3_column_int64(q,0);
        else if(rc!=SQLITE_DONE) status=MCM_STATUS_INTERNAL_ERROR;
        sqlite3_finalize(q);
        if(status) goto done;
    }
    if(registering || user){
        mcm_header nested=*h;
        nested.message_type=registering ? MCM_MSG_IMAGE_REGISTER : MCM_MSG_IMAGE_DISCARD;
        nested.payload_length=33;
        next=malloc(sizeof *next);
        if(!next){status=MCM_STATUS_INTERNAL_ERROR;goto done;}
        *next=*s;
        uint8_t frame[MCM_MAX_FRAME_SIZE];
        size_t frame_size=0;
        status=market_dispatch(next,user,&nested,(const uint8_t *)ref,frame,sizeof frame,&frame_size);
        if(status) goto done;
        if(campus_stage_core(s,next,0)<0){status=MCM_STATUS_INTERNAL_ERROR; goto done;}
    }
    status=ref_write(db,registering ? "INSERT OR IGNORE INTO media_verified VALUES(?)":
                                    "INSERT OR IGNORE INTO media_retired VALUES(?)",ref) ? MCM_STATUS_INTERNAL_ERROR : 0;
    if(!status && registering && sha[0]){
        q=statement(db,"INSERT INTO media_characteristics VALUES(?,?,?) ON CONFLICT(ref) DO UPDATE SET sha=excluded.sha "
            "WHERE media_characteristics.sha=excluded.sha AND media_characteristics.duration_ms=excluded.duration_ms");
        sqlite3_bind_text(q,1,ref,32,SQLITE_STATIC);sqlite3_bind_text(q,2,sha,64,SQLITE_STATIC);sqlite3_bind_int(q,3,duration);
        int rc=sqlite3_step(q);sqlite3_finalize(q);
        if(rc!=SQLITE_DONE || sqlite3_changes(db)!=1) status=MCM_STATUS_CONFLICT;
    }
done:
    if(!status && sqlite3_exec(db,"COMMIT",NULL,NULL,NULL)==SQLITE_OK){
        if(next) *s=*next;
    } else {
        if(!status) status=MCM_STATUS_INTERNAL_ERROR;
        sqlite3_exec(db,"ROLLBACK",NULL,NULL,NULL);
    }
    free(next);
    return status;
}
