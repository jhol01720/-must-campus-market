#include "campus_db.h"
#include "enhanced.h"
#include "campus_contacts.h"
#include "campus_incidents.h"
#include <string.h>

enum { NONE, OPEN, PROPOSED, AGREED, RESOLVED, REVIEW };
enum { FILE_CASE=1, PROPOSE, AGREE, CONFIRM, ESCALATE, REQUEST_RETURN };

static uint32_t number(const uint8_t *p) {
    return (uint32_t)p[0]<<24 | (uint32_t)p[1]<<16 | (uint32_t)p[2]<<8 | p[3];
}
static void put_number(uint8_t *p,uint32_t v) {
    p[0]=(uint8_t)(v>>24); p[1]=(uint8_t)(v>>16); p[2]=(uint8_t)(v>>8); p[3]=(uint8_t)v;
}

/* state, independent fulfillment bits, two reserved bytes, version, applicant, last actor, note. */
#define CASE_SIZE 272
static uint16_t transition(uint8_t *current,const uint8_t *input,uint32_t actor,unsigned bit) {
    uint8_t action=input[8], state=current[0];
    uint32_t version=number(current+4), requester=number(current+8);
    if (version!=number(input+4) || version==UINT32_MAX) return MCM_STATUS_CONFLICT;
    const uint8_t *note=input+25;
    if (action==FILE_CASE || action==REQUEST_RETURN || action==PROPOSE || action==ESCALATE) {
        if (!deal_text_valid(note)) return MCM_STATUS_INVALID_MESSAGE;
    } else {
        const uint8_t empty[256]={0};
        if (memcmp(empty,note,256)) return MCM_STATUS_INVALID_MESSAGE;
    }
    switch (action) {
    case REQUEST_RETURN:
        /* Keep a live proposal and its author intact when recording a return.
         * The new event retains the buyer's separate application text. */
        if (state!=NONE && state!=RESOLVED) {
            put_number(current+4,version+1);
            return 0;
        }
        current[0]=OPEN; current[1]=0; put_number(current+8,actor); break;
    case FILE_CASE:
        if (state!=NONE) return MCM_STATUS_INVALID_STATE;
        current[0]=OPEN; put_number(current+8,actor); break;
    case PROPOSE:
        if (state!=OPEN && state!=PROPOSED && state!=REVIEW) return MCM_STATUS_INVALID_STATE;
        current[0]=PROPOSED; current[1]=0; break;
    case AGREE:
        if (state!=PROPOSED || actor==number(current+12)) return MCM_STATUS_INVALID_STATE;
        current[0]=AGREED; break;
    case CONFIRM:
        if ((state==OPEN || state==PROPOSED) && actor==requester) current[0]=RESOLVED;
        else if (state==AGREED && !(current[1]&bit)) {
            current[1]|=(uint8_t)bit;
            if (current[1]==3) current[0]=RESOLVED;
        } else return MCM_STATUS_INVALID_STATE;
        break;
    case ESCALATE:
        if (state!=OPEN && state!=PROPOSED && state!=AGREED) return MCM_STATUS_INVALID_STATE;
        current[0]=REVIEW; break;
    default: return MCM_STATUS_INVALID_MESSAGE;
    }
    if (*note) memcpy(current+16,note,256);
    put_number(current+4,version+1); put_number(current+12,actor);
    return 0;
}

uint16_t campus_case(market_store *s,uint32_t user,const mcm_header *h,const uint8_t *p,
                     uint8_t *out,size_t *n) {
    int writing=h->message_type==MCM_MSG_CASE_ACTION;
    if (h->payload_length!=(writing?281u:4u)) return MCM_STATUS_INVALID_MESSAGE;
    uint32_t id=number(p);
    const mcm_trade *t=NULL;
    for (size_t i=0;i<s->trade_count;i++) if (s->trades[i].trade_id==id) { t=&s->trades[i]; break; }
    if (!t || (t->buyer_id!=user && t->seller_id!=user)) return MCM_STATUS_NOT_FOUND;
    if (t->state!=MCM_TRADE_COMPLETED) return MCM_STATUS_INVALID_STATE;
    sqlite3 *db=s->runtime->db;
    sqlite3_stmt *q=NULL;
    int rc,tx=0;
    uint16_t status=MCM_STATUS_INTERNAL_ERROR;
    if (writing) {
        if (sqlite3_exec(db,"BEGIN IMMEDIATE",NULL,NULL,NULL)!=SQLITE_OK) return status;
        tx=1;
        if (sqlite3_prepare_v2(db,"SELECT input,result FROM case_event WHERE trade=? AND actor=? AND nonce=?",-1,&q,NULL)!=SQLITE_OK) goto done;
        sqlite3_bind_int64(q,1,id); sqlite3_bind_int64(q,2,user); sqlite3_bind_blob(q,3,p+9,16,SQLITE_STATIC);
        rc=sqlite3_step(q);
        if (rc==SQLITE_ROW) {
            if (sqlite3_column_bytes(q,0)!=281 || sqlite3_column_bytes(q,1)!=CASE_SIZE) goto done;
            if (memcmp(p,sqlite3_column_blob(q,0),281)) { status=MCM_STATUS_CONFLICT; goto done; }
            memcpy(out,sqlite3_column_blob(q,1),CASE_SIZE);
            *n=CASE_SIZE; status=0; goto done;
        }
        if (rc!=SQLITE_DONE) goto done;
        sqlite3_finalize(q); q=NULL;
    }
    if (sqlite3_prepare_v2(db,"SELECT result FROM case_event WHERE trade=? ORDER BY version DESC LIMIT 1",-1,&q,NULL)!=SQLITE_OK) goto done;
    sqlite3_bind_int64(q,1,id);
    rc=sqlite3_step(q);
    if (rc==SQLITE_ROW && sqlite3_column_bytes(q,0)==CASE_SIZE) memcpy(out,sqlite3_column_blob(q,0),CASE_SIZE);
    else if (rc!=SQLITE_DONE) goto done;
    sqlite3_finalize(q); q=NULL;
    *n=CASE_SIZE;
    if (!writing) { status=0; goto done; }
    if (p[8]==REQUEST_RETURN) {
        if (user!=t->buyer_id) { status=MCM_STATUS_FORBIDDEN; goto done; }
        /* A buyer may reopen the receipt with a new client operation ID. */
        if (out[2]) { status=0; goto done; }
        int route=campus_return_route(db,id);
        if (route<0) goto done;
        out[2]=(uint8_t)route;
    }
    status=transition(out,p,user,t->seller_id==user?1u:2u);
    if (status) goto done;
    status=MCM_STATUS_INTERNAL_ERROR;
    if (sqlite3_prepare_v2(db,"INSERT INTO case_event(trade,version,actor,nonce,input,result) VALUES(?,?,?,?,?,?)",-1,&q,NULL)!=SQLITE_OK) goto done;
    sqlite3_bind_int64(q,1,id); sqlite3_bind_int64(q,2,number(out+4)); sqlite3_bind_int64(q,3,user);
    sqlite3_bind_blob(q,4,p+9,16,SQLITE_STATIC); sqlite3_bind_blob(q,5,p,281,SQLITE_STATIC);
    sqlite3_bind_blob(q,6,out,CASE_SIZE,SQLITE_STATIC);
    if (sqlite3_step(q)!=SQLITE_DONE) goto done;
    sqlite3_finalize(q); q=NULL;
    if (campus_incident_negotiation(db,t,user,p,out)!=0 || sqlite3_exec(db,"COMMIT",NULL,NULL,NULL)!=SQLITE_OK) goto done;
    tx=0; status=0;
done:
    sqlite3_finalize(q);
    if (tx) sqlite3_exec(db,"ROLLBACK",NULL,NULL,NULL);
    return status;
}
