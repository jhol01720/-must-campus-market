#include "campus_incidents.h"
#include "campus_move.h"
#include "campus_contacts.h"
#include "enhanced.h"
#include <stdarg.h>
#include <stdlib.h>
#include <string.h>

/* MCM1 authenticates the actor. All case effects, material links, notifications and the
 * original response commit together. Desk projections read this same database. */
enum { FILE_REPORT=1, CLAIM, REQUEST, REPLY, EVIDENCE, DECIDE, APPEAL, REVIEW, NOTIFY };
enum { NO_ACTION, NONE, CORRECT, UNLIST, BAN, UPHOLD, REVOKE, CHANGE };
enum { QUEUED, CLAIMED, AWAITING, DECIDED, APPEALED, REVIEWED, NEGOTIATING, ARCHIVED, RESOLVED };
static const char *const kinds[]={"","file","claim","request_evidence","reply","evidence","decide","appeal","review","notify"};
static const char *const outcomes[]={"","none","correct","unlist","ban_publish","uphold","revoke","change"};
enum { FACT_SIZE=97, TEXT_SIZE=513, MEDIA_COUNT=3, CITE_COUNT=8,
       FORM_SIZE=48+FACT_SIZE+2*TEXT_SIZE+33*MEDIA_COUNT+4*CITE_COUNT, RESULT_SIZE=13 };

static sqlite3_stmt *query(sqlite3 *db,const char *format,...) {
    va_list args;
    va_start(args,format);
    char *sql=sqlite3_vmprintf(format,args);
    va_end(args);
    sqlite3_stmt *q=NULL;
    if (sql) sqlite3_prepare_v2(db,sql,-1,&q,NULL);
    sqlite3_free(sql);
    return q;
}
static int finish(sqlite3_stmt *q) {
    int rc=sqlite3_step(q);
    sqlite3_finalize(q);
    return rc==SQLITE_DONE?0:-1;
}
/* Queries passed here return a nonnegative integer; missing rows return zero. */
static sqlite3_int64 value(sqlite3_stmt *q) {
    int rc=sqlite3_step(q);
    sqlite3_int64 result=rc==SQLITE_ROW?sqlite3_column_int64(q,0):(rc==SQLITE_DONE?0:-1);
    sqlite3_finalize(q);
    return result;
}
static uint32_t word(const uint8_t *p) {
    return (uint32_t)p[0]<<24 | (uint32_t)p[1]<<16 | (uint32_t)p[2]<<8 | p[3];
}
static void put(uint8_t *p,uint32_t v) {
    p[0]=(uint8_t)(v>>24); p[1]=(uint8_t)(v>>16); p[2]=(uint8_t)(v>>8); p[3]=(uint8_t)v;
}
static int config(const char *key,int fallback) {
    const char *v=getenv(key);
    char *end;
    if (!v || !*v) return fallback;
    long n=strtol(v,&end,10);
    return *end || n<1 || n>31536000 ? fallback:(int)n;
}
/* The two public report entry points share one rolling per-account budget. Old
 * receipts and materials attached to an existing source do not consume a slot. */
sqlite3_int64 campus_incident_quota(sqlite3 *db,uint32_t actor,uint32_t now) {
    int window=config("MCM_INCIDENT_WINDOW",600),limit=config("MCM_INCIDENT_LIMIT",5);
    sqlite3_int64 cutoff=(sqlite3_int64)now-window;
    return value(query(db,"SELECT created+%d FROM (SELECT u.created FROM incident_source u "
        "WHERE u.actor=%u AND u.created>%lld AND NOT EXISTS(SELECT 1 FROM incident_negotiation n WHERE n.case_id=u.case_id) "
        "UNION ALL SELECT created FROM safety_report r WHERE actor=%u AND created>%lld AND NOT EXISTS(SELECT 1 FROM safety_link l WHERE l.report_id=r.id)) ORDER BY created DESC LIMIT 1 OFFSET %d",
        window,actor,cutoff,actor,cutoff,limit-1));
}
static int staff_member(sqlite3 *db,uint32_t uid) {
    const char *demo=getenv("MCM_CLASSROOM_REVIEWER");
    if (demo && !strcmp(demo,"1"))
        return value(query(db,"SELECT count(*) FROM identity WHERE uid=%u AND email='test.stuz@student.must.edu.mo' AND name='stuZ'",uid))==1;
    const char *p=getenv("MCM_CASE_STAFF_IDS");
    while (p && *p) {
        char *end;
        unsigned long n=strtoul(p,&end,10);
        if (end==p) return 0;
        while (*end==' ') end++;
        if ((*end==',' || !*end) && n==uid) return 1;
        p=*end==','?end+1:NULL;
    }
    return 0;
}

int campus_incident_schema(sqlite3 *db) {
    const char *schema=
        "CREATE TABLE IF NOT EXISTS incident(id INTEGER PRIMARY KEY,trade INTEGER NOT NULL,item INTEGER NOT NULL,"
        "thread INTEGER NOT NULL,buyer INTEGER NOT NULL,seller INTEGER NOT NULL,fact TEXT NOT NULL,"
        "state INTEGER NOT NULL DEFAULT 0,version INTEGER NOT NULL DEFAULT 0,staff INTEGER NOT NULL DEFAULT 0,"
        "decision_staff INTEGER NOT NULL DEFAULT 0,waiting INTEGER NOT NULL DEFAULT 0,due INTEGER NOT NULL DEFAULT 0,"
        "effect INTEGER NOT NULL DEFAULT 0,target INTEGER NOT NULL DEFAULT 0,until_at INTEGER NOT NULL DEFAULT 0,"
        "UNIQUE(trade,thread,item,fact));"
        "CREATE TABLE IF NOT EXISTS incident_scope(case_id INTEGER PRIMARY KEY REFERENCES incident,fact TEXT,meeting_version INTEGER);"
        "CREATE TABLE IF NOT EXISTS safety_link(report_id INTEGER PRIMARY KEY REFERENCES safety_report,case_id INTEGER REFERENCES incident);"
        "CREATE INDEX IF NOT EXISTS safety_link_case ON safety_link(case_id);"
        "CREATE TABLE IF NOT EXISTS incident_negotiation(case_id INTEGER PRIMARY KEY REFERENCES incident,"
        "trade INTEGER NOT NULL UNIQUE REFERENCES order_terms(id),archive_at INTEGER DEFAULT 0,escalation_version INTEGER DEFAULT 0);"
        "CREATE TABLE IF NOT EXISTS incident_past_negotiation(case_id INTEGER PRIMARY KEY REFERENCES incident,"
        "trade INTEGER NOT NULL REFERENCES order_terms(id),last_version INTEGER NOT NULL);"
        "CREATE TABLE IF NOT EXISTS incident_hold(item INTEGER PRIMARY KEY REFERENCES catalog);"
        "CREATE INDEX IF NOT EXISTS incident_deadline ON incident(until_at) WHERE until_at>0;"
        "CREATE INDEX IF NOT EXISTS incident_due ON incident(due) WHERE due>0;"
        "CREATE TABLE IF NOT EXISTS incident_event(id INTEGER PRIMARY KEY,case_id INTEGER NOT NULL REFERENCES incident,"
        "version INTEGER NOT NULL,kind TEXT NOT NULL,actor INTEGER NOT NULL,note TEXT NOT NULL DEFAULT '',"
        "target INTEGER NOT NULL DEFAULT 0,outcome TEXT NOT NULL DEFAULT '',replacement TEXT NOT NULL DEFAULT '',"
        "until_at INTEGER NOT NULL DEFAULT 0,basis TEXT NOT NULL DEFAULT '',single_review INTEGER DEFAULT 0,"
        "created INTEGER NOT NULL,state INTEGER NOT NULL,UNIQUE(case_id,version));"
        "CREATE TABLE IF NOT EXISTS incident_replayed_event(event_id INTEGER PRIMARY KEY REFERENCES incident_event);"
        "CREATE TABLE IF NOT EXISTS incident_media(event_id INTEGER REFERENCES incident_event,ref TEXT NOT NULL,"
        "PRIMARY KEY(event_id,ref));"
        "CREATE TABLE IF NOT EXISTS message_clock(message INTEGER PRIMARY KEY REFERENCES message,created INTEGER NOT NULL);"
        "CREATE TABLE IF NOT EXISTS incident_message(event_id INTEGER NOT NULL REFERENCES incident_event,message INTEGER NOT NULL REFERENCES message,"
        "sender INTEGER NOT NULL,body BLOB NOT NULL,created INTEGER,PRIMARY KEY(event_id,message));"
        "CREATE TABLE IF NOT EXISTS incident_citation(event_id INTEGER REFERENCES incident_event,cited INTEGER REFERENCES incident_event,PRIMARY KEY(event_id,cited));"
        "CREATE TABLE IF NOT EXISTS incident_source(case_id INTEGER REFERENCES incident,actor INTEGER,created INTEGER,PRIMARY KEY(case_id,actor));"
        "CREATE INDEX IF NOT EXISTS incident_quota ON incident_source(actor,created);"
        "CREATE TABLE IF NOT EXISTS incident_receipt(actor INTEGER,nonce BLOB,input BLOB NOT NULL,result BLOB NOT NULL,PRIMARY KEY(actor,nonce));"
        "CREATE TABLE IF NOT EXISTS incident_access(case_id INTEGER,actor INTEGER,action TEXT,ref TEXT,at INTEGER);"
        "CREATE TABLE IF NOT EXISTS incident_notice(event_id INTEGER REFERENCES incident_event,recipient INTEGER,read_at INTEGER,PRIMARY KEY(event_id,recipient));";
    return sqlite3_exec(db,schema,NULL,NULL,NULL)==SQLITE_OK?0:-1;
}

typedef struct {
    uint32_t id,trade,item,thread,buyer,seller,state,version,staff,decision_staff,effect,target,until,waiting;
} record;

static uint16_t load(sqlite3 *db,uint32_t id,record *r) {
    sqlite3_stmt *q=query(db,"SELECT trade,item,thread,buyer,seller,state,version,staff,decision_staff,effect,target,until_at,waiting FROM incident WHERE id=%u",id);
    int rc=sqlite3_step(q);
    if (rc==SQLITE_ROW) {
        *r=(record){id,sqlite3_column_int64(q,0),sqlite3_column_int64(q,1),sqlite3_column_int64(q,2),
            sqlite3_column_int64(q,3),sqlite3_column_int64(q,4),sqlite3_column_int(q,5),sqlite3_column_int64(q,6),
            sqlite3_column_int64(q,7),sqlite3_column_int64(q,8),sqlite3_column_int(q,9),sqlite3_column_int64(q,10),
            sqlite3_column_int64(q,11),sqlite3_column_int64(q,12)};
    }
    sqlite3_finalize(q);
    return rc==SQLITE_ROW?0:(rc==SQLITE_DONE?MCM_STATUS_NOT_FOUND:MCM_STATUS_INTERNAL_ERROR);
}
static int party(const record *r,uint32_t uid) {
    return uid && (uid==r->seller || uid==r->buyer);
}
static int source(sqlite3 *db,uint32_t id,uint32_t actor) {
    return value(query(db,"SELECT COUNT(*) FROM incident_source WHERE case_id=%u AND actor=%u",id,actor))==1;
}
static int visible_party(sqlite3 *db,const record *r,uint32_t uid) {
    if (!party(r,uid)) return 0;
    return value(query(db,"SELECT NOT EXISTS(SELECT 1 FROM safety_link WHERE case_id=%u) OR "
        "EXISTS(SELECT 1 FROM incident_source WHERE case_id=%u AND actor=%u) OR "
        "EXISTS(SELECT 1 FROM incident_event WHERE case_id=%u AND kind='file') OR "
        "EXISTS(SELECT 1 FROM incident_notice n JOIN incident_event e ON e.id=n.event_id WHERE e.case_id=%u AND n.recipient=%u)",
        r->id,r->id,uid,r->id,r->id,uid))==1;
}
static int reviewer(sqlite3 *db,const record *r,uint32_t actor) {
    return staff_member(db,actor) && !party(r,actor) && !source(db,r->id,actor);
}
static int audit(sqlite3 *db,uint32_t id,uint32_t actor,const char *what,const char *ref) {
    return finish(query(db,"INSERT INTO incident_access VALUES(%u,%u,%Q,%Q,%u)",id,actor,what,ref,move_now()));
}

uint16_t campus_evidence_media_access(sqlite3 *db,uint32_t viewer,const char *ref,uint32_t id) {
    record r;
    uint16_t status=load(db,id,&r);
    if (status) return status;
    int assigned=reviewer(db,&r,viewer) && r.staff==viewer;
    int all=visible_party(db,&r,viewer) || assigned;
    if (!all && !source(db,id,viewer)) return MCM_STATUS_FORBIDDEN;
    sqlite3_int64 allowed=value(query(db,"SELECT COUNT(*) FROM incident_media m JOIN incident_event e ON e.id=m.event_id "
        "WHERE e.case_id=%u AND m.ref=%Q AND (%u OR e.actor=%u)",id,ref,all,viewer));
    if (!allowed && all && r.trade) {
        sqlite3_stmt *q=query(db,"SELECT body FROM order_terms WHERE id=%u",r.trade);
        if (sqlite3_step(q)==SQLITE_ROW && sqlite3_column_bytes(q,0)==436 && strlen(ref)==32) {
            const uint8_t *p=sqlite3_column_blob(q,0);
            for (unsigned i=0;i<p[336] && i<3;i++) if (!memcmp(ref,p+337+33*i,33)) allowed=1;
        }
        sqlite3_finalize(q);
    }
    if (allowed<=0) return MCM_STATUS_FORBIDDEN;
    return audit(db,id,viewer,"view_media",ref)?MCM_STATUS_INTERNAL_ERROR:0;
}

typedef struct {
    uint32_t actor,op,outcome,replacement,block,case_id,trade,item,thread,version,target,until;
    const char *fact,*note,*basis;
    const uint8_t *media,*cites,*messages;
    unsigned message_count;
    uint32_t duration_seconds;
} form;
static int clean(const uint8_t *p,size_t n) {
    if (!*p) { for(size_t i=1;i<n;i++) if (p[i]) return 0; return 1; }
    return mcm_nonblank_single_line(p,n);
}
static int parse(const uint8_t *p,uint32_t actor,size_t length,form *f) {
    *f=(form){actor,p[16],p[17],p[18],p[19],word(p+20),word(p+24),word(p+28),word(p+32),word(p+36),word(p+40),word(p+44),
        (const char *)p+48,(const char *)p+48+FACT_SIZE,(const char *)p+48+FACT_SIZE+TEXT_SIZE,
        p+48+FACT_SIZE+2*TEXT_SIZE,p+48+FACT_SIZE+2*TEXT_SIZE+33*MEDIA_COUNT,NULL,0,0};
    if (length==FORM_SIZE+4) {
        uint32_t effect=f->op==REVIEW ? f->replacement : f->outcome;
        f->duration_seconds=word(p+FORM_SIZE);
        if (!f->duration_seconds || f->until || effect<CORRECT || effect>BAN ||
            (f->op!=DECIDE && !(f->op==REVIEW && f->outcome==CHANGE))) return -1;
    } else if (length!=FORM_SIZE) {
        unsigned count=p[FORM_SIZE];
        if (!count || count>CITE_COUNT || length!=FORM_SIZE+1+4*count ||
            (f->op!=FILE_REPORT && f->op!=REPLY && f->op!=EVIDENCE && f->op!=APPEAL)) return -1;
        f->messages=p+FORM_SIZE+1; f->message_count=count;
        for (unsigned i=0;i<count;i++) {
            uint32_t id=word(f->messages+4*i);
            if (!id) return -1;
            for (unsigned j=0;j<i;j++) if (word(f->messages+4*j)==id) return -1;
        }
    }
    const uint8_t zero[16]={0};
    if (!memcmp(p,zero,16) || f->op<FILE_REPORT || f->op>NOTIFY || f->outcome>CHANGE || f->replacement>BAN || f->block>1 ||
        !clean((const uint8_t *)f->fact,FACT_SIZE) || !clean((const uint8_t *)f->note,TEXT_SIZE) || !clean((const uint8_t *)f->basis,TEXT_SIZE)) return -1;
    for (size_t i=0;i<MEDIA_COUNT;i++) {
        const uint8_t *ref=f->media+33*i;
        if (!clean(ref,33) || (*ref && (strlen((const char *)ref)!=32 || strspn((const char *)ref,"0123456789abcdef")!=32))) return -1;
    }
    return 0;
}
static int deliver(sqlite3 *db,uint32_t eid,uint32_t uid) {
    if (!uid) return 0;
    return finish(query(db,"INSERT OR IGNORE INTO incident_notice(event_id,recipient) VALUES(%u,%u)",eid,uid)) ||
           finish(query(db,"INSERT OR IGNORE INTO case_mail(event_id,recipient) VALUES('%u',%u)",eid,uid));
}
static int public_sources(sqlite3 *db,uint32_t cid,uint32_t eid,uint32_t exclude) {
    sqlite3_stmt *q=query(db,"SELECT actor FROM incident_source WHERE case_id=%u AND actor<>%u",cid,exclude);
    int rc;
    while ((rc=sqlite3_step(q))==SQLITE_ROW)
        if (deliver(db,eid,(uint32_t)sqlite3_column_int64(q,0))) break;
    sqlite3_finalize(q);
    return rc==SQLITE_DONE?0:-1;
}
static int both(sqlite3 *db,const record *r,uint32_t eid) {
    if (value(query(db,"SELECT EXISTS(SELECT 1 FROM safety_link WHERE case_id=%u) AND NOT EXISTS("
                       "SELECT 1 FROM incident_event WHERE case_id=%u AND kind IN('file','reply','evidence','appeal'))",r->id,r->id))==1)
        return public_sources(db,r->id,eid,0);
    if (deliver(db,eid,r->seller) || deliver(db,eid,r->buyer)) return -1;
    return r->buyer?0:public_sources(db,r->id,eid,r->seller);
}
static int notices(sqlite3 *db,const record *r,const form *f,uint32_t eid) {
    switch(f->op) {
    case REQUEST: case NOTIFY: return deliver(db,eid,f->target);
    case REVIEW: case DECIDE: return both(db,r,eid);
    case FILE_REPORT: case REPLY: case EVIDENCE: case APPEAL:
        if (r->staff && r->staff!=f->actor && deliver(db,eid,r->staff)) return -1;
        if (r->buyer) return deliver(db,eid,f->actor==r->seller?r->buyer:r->seller);
        if (f->actor==r->seller) return public_sources(db,r->id,eid,r->seller);
        /* A repeated allegation alone adds provenance. Only a new source with
         * corroborating media, a first filing, or a substantive follow-up alerts the seller. */
        if (f->op==FILE_REPORT && r->version!=1 && !*f->media && !f->message_count) return 0;
        return deliver(db,eid,r->seller);
    default: return 0;
    }
}

static int starts_remedy_round(unsigned state,unsigned op,unsigned result_state) {
    return (state==DECIDED || state==REVIEWED || state==APPEALED) &&
           (op==2 || op==5 || (op==6 && result_state==1));
}

/* Called inside the existing native after-sale transaction. Opening a dispute starts
 * negotiation; escalation places the same timeline in the staff queue. */
static int stage_negotiation(sqlite3 *db,const mcm_trade *trade,uint32_t actor,const uint8_t *input,const uint8_t *result,uint32_t now,int imported) {
    uint32_t tid=trade->trade_id,op=input[8];
    static const char *const labels[]={"","open","propose","agree","fulfill","escalate","return"};
    sqlite3_int64 cid=value(query(db,"SELECT case_id FROM incident_negotiation WHERE trade=%u",tid));
    if (cid<0 || op<1 || op>6) return -1;
    record r={0};
    if (cid && load(db,(uint32_t)cid,&r)) return -1;
    uint32_t version=word(result+4);
    /* A later remedy may be disputed while the original decision is still effective
     * or being appealed. Keep the original event stream, assignment and effect intact. */
    int next_round=starts_remedy_round(r.state,op,result[0]);
    if (next_round) {
        if (finish(query(db,"INSERT INTO incident_past_negotiation VALUES(%lld,%u,%u)",cid,tid,version-1)) ||
            finish(query(db,"DELETE FROM incident_negotiation WHERE case_id=%lld",cid))) return -1;
    }
    if (!cid || next_round) {
        if (finish(query(db,"INSERT INTO incident(trade,thread,item,buyer,seller,fact,state) VALUES(%u,%u,%u,%u,%u,"
                         "char(30)||CASE WHEN %u THEN printf('原订单售后协商 · 第 %%u 版',%u) ELSE '原订单售后协商' END,%u)",
                         tid,trade->offer_id,trade->item_id,trade->buyer_id,trade->seller_id,next_round,version,NEGOTIATING))) return -1;
        cid=sqlite3_last_insert_rowid(db);
        if (finish(query(db,"INSERT INTO incident_negotiation(case_id,trade) VALUES(%lld,%u)",cid,tid)) ||
            finish(query(db,"INSERT INTO incident_source VALUES(%lld,%u,0)",cid,actor)) ||
            load(db,(uint32_t)cid,&r)) return -1;
    }
    if (r.version==UINT32_MAX) return -1;
    uint32_t other=actor==r.seller?r.buyer:r.seller;
    int ongoing=r.state==NEGOTIATING || r.state==ARCHIVED || r.state==RESOLVED;
    if (op==5 && ongoing) r.state=QUEUED;
    else if (ongoing) r.state=result[0]==4?RESOLVED:NEGOTIATING;
    int waiting=r.state==NEGOTIATING;
    /* During intervention the assignee owns the evidence request and its deadline. */
    if (finish(query(db,"UPDATE incident SET state=%u,version=version+1,waiting=CASE WHEN %u THEN %u ELSE waiting END,"
                     "due=CASE WHEN %u THEN %lld ELSE due END WHERE id=%u",r.state,ongoing,waiting?other:0,
                     ongoing,waiting?(sqlite3_int64)now+config("MCM_INCIDENT_REMINDER",172800):0,r.id)) ||
        finish(query(db,"UPDATE incident_negotiation SET archive_at=%lld,"
                     "escalation_version=CASE WHEN %u=5 THEN %u ELSE escalation_version END WHERE case_id=%u",
                     waiting?(sqlite3_int64)now+config("MCM_INCIDENT_ARCHIVE",1209600):0,op,word(result+4),r.id)) ||
        finish(query(db,"INSERT INTO incident_event(case_id,version,kind,actor,note,target,created,state) VALUES(%u,%u,%Q,%u,%Q,%u,%u,%u)",
                     r.id,r.version+1,labels[op],actor,(const char *)input+25,other,now,r.state))) return -1;
    uint32_t eid=(uint32_t)sqlite3_last_insert_rowid(db);
    return imported ? 0 : (deliver(db,eid,other) || (r.staff && deliver(db,eid,r.staff)));
}

int campus_incident_negotiation(sqlite3 *db,const mcm_trade *trade,uint32_t actor,const uint8_t *input,const uint8_t *result) {
    return stage_negotiation(db,trade,actor,input,result,move_now(),0);
}

/* Older SQLite stores already contain the native 281/272-byte after-sale events
 * and scoped staff opinions. Use their original material and timestamps; importing
 * a prior staff action must not send a second notification or create a restriction. */
static int import_negotiation(sqlite3 *db,const mcm_trade *trade) {
    uint32_t tid=trade->trade_id;
    sqlite3_stmt *q=query(db,"SELECT e.actor,e.input,e.result,e.created,a.staff,a.decision,"
        "(SELECT min(at) FROM case_access WHERE trade=e.trade AND version=e.version AND action='claim'),"
        "(SELECT min(at) FROM case_access WHERE trade=e.trade AND version=e.version AND action='decide') "
        "FROM case_event e LEFT JOIN case_assignment a ON a.trade=e.trade AND a.version=e.version "
        "AND substr(e.input,9,1)=x'05' WHERE e.trade=%u ORDER BY e.version",tid);
    int rc;
    while ((rc=sqlite3_step(q))==SQLITE_ROW) {
        if (sqlite3_column_bytes(q,1)!=281 || sqlite3_column_bytes(q,2)!=272) break;
        const uint8_t *input=sqlite3_column_blob(q,1);
        if (!memchr(input+25,0,256) ||
            stage_negotiation(db,trade,sqlite3_column_int64(q,0),input,sqlite3_column_blob(q,2),sqlite3_column_int64(q,3),1)) break;
        uint32_t staff=sqlite3_column_int64(q,4);
        if (!staff) continue;
        sqlite3_int64 id=value(query(db,"SELECT case_id FROM incident_negotiation WHERE trade=%u",tid));
        const char *decision=(const char *)sqlite3_column_text(q,5);
        if (id<=0 || finish(query(db,"INSERT INTO incident_event(case_id,version,kind,actor,state,created) "
            "SELECT id,version+1,'claim',%u,%u,%lld FROM incident WHERE id=%lld",staff,CLAIMED,sqlite3_column_int64(q,6),id)) ||
            finish(query(db,"UPDATE incident SET state=%u,staff=%u,version=version+1 WHERE id=%lld",CLAIMED,staff,id))) break;
        if (decision && (finish(query(db,"INSERT INTO incident_event(case_id,version,kind,actor,state,note,outcome,created) "
            "SELECT id,version+1,'decide',%u,%u,%Q,'none',%lld FROM incident WHERE id=%lld",staff,DECIDED,decision,sqlite3_column_int64(q,7),id)) ||
            finish(query(db,"UPDATE incident SET state=%u,effect=%u,decision_staff=%u,version=version+1 WHERE id=%lld",DECIDED,NONE,staff,id)))) break;
    }
    sqlite3_finalize(q);
    if (rc!=SQLITE_DONE) return -1;
    uint32_t now=move_now();
    return finish(query(db,"UPDATE incident SET due=0 WHERE trade=%u AND due<=%u",tid,now)) ||
        finish(query(db,"UPDATE incident SET state=%u,waiting=0,due=0 WHERE id IN "
                        "(SELECT case_id FROM incident_negotiation WHERE trade=%u AND archive_at BETWEEN 1 AND %u)",ARCHIVED,tid,now)) ||
        finish(query(db,"UPDATE incident_negotiation SET archive_at=0 WHERE trade=%u AND archive_at<=%u",tid,now));
}

/* Older step-five servers accepted escalation after a decision but left it in
 * that closed incident. Replay only the outstanding native round into the desk
 * without resending its notifications or replacing an original case receipt. */
static int restore_pending_rounds(sqlite3 *db,const market_store *s) {
    for(size_t i=0;i<s->trade_count;i++) {
        const mcm_trade *trade=&s->trades[i];
        sqlite3_int64 cid=value(query(db,"SELECT n.case_id FROM incident_negotiation n "
            "JOIN incident i ON i.id=n.case_id WHERE n.trade=%u AND i.state IN(%u,%u,%u) AND "
            "EXISTS(SELECT 1 FROM incident_event e WHERE e.case_id=i.id AND e.state IN(%u,%u,%u) "
            "AND e.kind IN('open','propose','agree','fulfill','escalate','return'))",
            trade->trade_id,DECIDED,APPEALED,REVIEWED,DECIDED,APPEALED,REVIEWED));
        if (cid<0) return -1;
        if (!cid) continue;
        /* Native remedy events are appended exactly once, in receipt order. Keep the
         * original event IDs for party notifications, and bound the archived staff view
         * at the first remedy which opened a later round. */
        sqlite3_stmt *q=query(db,"WITH remedies AS (SELECT version,state,row_number() OVER (ORDER BY version DESC)-1 AS newer "
            "FROM incident_event WHERE case_id=%lld AND kind IN('open','propose','agree','fulfill','escalate','return')) "
            "SELECT r.version,c.version,r.state,c.input,c.result FROM remedies r JOIN case_event c ON c.trade=%u AND "
            "c.version=(SELECT max(version) FROM case_event WHERE trade=c.trade)-r.newer ORDER BY r.version",
            cid,trade->trade_id);
        sqlite3_int64 first=0,version=0;
        int rc;
        while ((rc=sqlite3_step(q))==SQLITE_ROW) {
            if (sqlite3_column_bytes(q,3)!=281 || sqlite3_column_bytes(q,4)!=272) break;
            const uint8_t *input=sqlite3_column_blob(q,3),*result=sqlite3_column_blob(q,4);
            if (starts_remedy_round(sqlite3_column_int(q,2),input[8],result[0])) {
                first=sqlite3_column_int64(q,0);
                version=sqlite3_column_int64(q,1);
                break;
            }
        }
        sqlite3_finalize(q);
        if (rc==SQLITE_DONE) continue;
        if (!first || finish(query(db,"INSERT INTO incident_replayed_event SELECT id FROM incident_event "
                 "WHERE case_id=%lld AND version>=%lld AND kind IN('open','propose','agree','fulfill','escalate','return')",
                 cid,first))) return -1;
        q=query(db,"SELECT actor,input,result,created FROM case_event WHERE trade=%u AND version>=%lld ORDER BY version",
                               trade->trade_id,version);
        while((rc=sqlite3_step(q))==SQLITE_ROW) {
            if (sqlite3_column_bytes(q,1)!=281 || sqlite3_column_bytes(q,2)!=272 ||
                !memchr((const uint8_t *)sqlite3_column_blob(q,1)+25,0,256) ||
                stage_negotiation(db,trade,sqlite3_column_int64(q,0),sqlite3_column_blob(q,1),
                                  sqlite3_column_blob(q,2),sqlite3_column_int64(q,3),1)) break;
        }
        sqlite3_finalize(q);
        if (rc!=SQLITE_DONE) return -1;
    }
    /* Restore a lost evidence timer from the last request in its review cycle.
     * A recorded response or reminder still counts across the upgrade. */
    return finish(query(db,"WITH requests AS ("
        "SELECT i.id,r.target,r.created,"
        "EXISTS(SELECT 1 FROM incident_event e WHERE e.case_id=i.id AND e.version>r.version AND "
        "e.kind IN ('reply','evidence') AND e.actor=r.target) AS answered,"
        "EXISTS(SELECT 1 FROM incident_event e WHERE e.case_id=i.id AND e.version>r.version AND e.kind='reminder') AS reminded "
        "FROM incident i JOIN incident_event r ON r.case_id=i.id "
        "WHERE i.state IN(%u,%u) AND i.waiting=0 AND i.due=0 AND r.kind='request_evidence' AND NOT EXISTS("
        "SELECT 1 FROM incident_event e WHERE e.case_id=i.id AND e.version>r.version "
        "AND e.kind IN ('request_evidence','decide','appeal','review')) AND EXISTS("
        "SELECT 1 FROM incident_event e WHERE e.case_id=i.id AND e.version>r.version "
        "AND e.kind IN ('propose','agree','fulfill','escalate','return'))) "
        "UPDATE incident SET waiting=CASE WHEN answered THEN 0 ELSE requests.target END,"
        "due=CASE WHEN answered OR reminded THEN 0 ELSE requests.created+%u END,"
        "state=CASE WHEN answered AND state=%u THEN %u ELSE state END "
        "FROM requests WHERE incident.id=requests.id AND (NOT answered OR state=%u)",
        AWAITING,APPEALED,config("MCM_INCIDENT_REMINDER",172800),AWAITING,CLAIMED,AWAITING));
}

int campus_incident_upgrade(sqlite3 *db,const market_store *s) {
    for (;;) {
        sqlite3_int64 id=value(query(db,"SELECT e.trade FROM case_event e WHERE NOT EXISTS "
            "(SELECT 1 FROM incident_negotiation n WHERE n.trade=e.trade) LIMIT 1"));
        if (!id) break;
        if (id<0) return -1;
        size_t i=0;
        while (i<s->trade_count && s->trades[i].trade_id!=id) i++;
        if (i==s->trade_count || import_negotiation(db,&s->trades[i])) return -1;
    }
    for (;;) {
        sqlite3_stmt *q=query(db,"SELECT id,trade FROM safety_report r WHERE NOT EXISTS "
                                "(SELECT 1 FROM safety_link l WHERE l.report_id=r.id) ORDER BY r.id LIMIT 1");
        int rc=sqlite3_step(q);
        uint32_t rid=rc==SQLITE_ROW?sqlite3_column_int64(q,0):0,tid=rc==SQLITE_ROW?sqlite3_column_int64(q,1):0;
        sqlite3_finalize(q);
        if (rc==SQLITE_DONE) return restore_pending_rounds(db,s);
        if (rc!=SQLITE_ROW) return -1;
        size_t i=0;
        while (i<s->trade_count && s->trades[i].trade_id!=tid) i++;
        if (i==s->trade_count || campus_incident_handoff(db,&s->trades[i],rid,1)) return -1;
    }
}

/* Legacy safety receipts identify a frozen meeting version. A modern trade
 * report can cite the same fact; preserve a separate case when the meeting changes. */
static sqlite3_int64 fact_case(sqlite3 *db,const record *scope,const char *fact,uint32_t version,int handoff) {
    sqlite3_int64 id=value(query(db,"SELECT i.id FROM incident i LEFT JOIN incident_scope s ON s.case_id=i.id "
        "WHERE i.trade=%u AND i.item=%u AND i.thread=%u AND coalesce(s.fact,i.fact)=%Q AND "
        "(coalesce(s.meeting_version,0)=%u OR (%u=0 AND NOT EXISTS(SELECT 1 FROM safety_link l WHERE l.case_id=i.id))) "
        "ORDER BY (coalesce(s.meeting_version,0)=%u) DESC,i.id LIMIT 1",
        scope->trade,scope->item,scope->thread,fact,version,handoff,version));
    if (id) return id;
    if (finish(query(db,"INSERT INTO incident(trade,thread,item,buyer,seller,fact) VALUES(%u,%u,%u,%u,%u,"
        "CASE WHEN EXISTS(SELECT 1 FROM incident WHERE trade=%u AND thread=%u AND item=%u AND fact=%Q) "
        "THEN char(29)||%u||char(30)||%Q ELSE %Q END)",scope->trade,scope->thread,scope->item,scope->buyer,scope->seller,
        scope->trade,scope->thread,scope->item,fact,version,fact,fact))) return -1;
    id=sqlite3_last_insert_rowid(db);
    if (finish(query(db,"INSERT INTO incident_scope VALUES(%lld,%Q,%u)",id,fact,version))) return -1;
    return id;
}

/* The caller owns the same transaction as the immutable report and its nonce.
 * No disclosure or alert to the other party occurs on a private safety filing. */
uint16_t campus_incident_handoff(sqlite3 *db,const mcm_trade *trade,uint32_t rid,int historical) {
    sqlite3_int64 known=value(query(db,"SELECT case_id FROM safety_link WHERE report_id=%u",rid));
    if (known) return known<0?MCM_STATUS_INTERNAL_ERROR:0;
    sqlite3_stmt *q=query(db,"SELECT actor,version,reason,created,staff,decision FROM safety_report WHERE id=%u AND trade=%u",rid,trade->trade_id);
    uint16_t status=MCM_STATUS_INTERNAL_ERROR;
    if (sqlite3_step(q)!=SQLITE_ROW) goto done;
    uint32_t actor=sqlite3_column_int64(q,0),version=sqlite3_column_int64(q,1),now=sqlite3_column_int64(q,3);
    const char *reason=(const char *)sqlite3_column_text(q,2);
    record scope={.trade=trade->trade_id,.item=trade->item_id,.thread=trade->offer_id,.seller=trade->seller_id,.buyer=trade->buyer_id};
    sqlite3_int64 cid=fact_case(db,&scope,reason,version,1);
    record r;
    if (cid<=0 || load(db,(uint32_t)cid,&r) || r.version==UINT32_MAX ||
        finish(query(db,"INSERT INTO safety_link VALUES(%u,%lld)",rid,cid))) goto done;
    if (!historical && !source(db,r.id,actor)) {
        sqlite3_int64 reset=campus_incident_quota(db,actor,now);
        if (reset<0) goto done;
        if (reset) { status=MCM_STATUS_INCIDENT_LIMIT; goto done; }
    }
    if (finish(query(db,"INSERT OR IGNORE INTO incident_source VALUES(%u,%u,%u)",r.id,actor,now)) ||
        finish(query(db,"INSERT INTO incident_event(case_id,version,kind,actor,note,created,state) VALUES(%u,%u,'handoff',%u,%Q,%u,%u)",
                     r.id,r.version+1,actor,reason,now,r.state)) ||
        finish(query(db,"UPDATE incident SET version=version+1 WHERE id=%u",r.id))) goto done;
    uint32_t prior_staff=sqlite3_column_int64(q,4);
    const char *prior_note=(const char *)sqlite3_column_text(q,5);
    if (historical && prior_staff) {
        uint32_t prior_state=prior_note?DECIDED:CLAIMED;
        if (finish(query(db,"INSERT INTO incident_event(case_id,version,kind,actor,note,created,state) "
               "SELECT id,version+1,%Q,%u,%Q,coalesce((SELECT min(at) FROM safety_access WHERE report=%u AND action=%Q),0),%u "
               "FROM incident WHERE id=%u",prior_note?"decide":"claim",prior_staff,prior_note?prior_note:"",rid,prior_note?"decide":"claim",prior_state,r.id)) ||
            finish(query(db,"UPDATE incident SET version=version+1,staff=%u,state=%u,decision_staff=CASE WHEN %u THEN %u ELSE decision_staff END WHERE id=%u",
                         prior_staff,prior_state,prior_note!=NULL,prior_staff,r.id))) goto done;
    } else if (r.staff || r.decision_staff) {
        if (finish(query(db,"UPDATE safety_report SET staff=nullif(%u,0),decision=(SELECT note FROM incident_event WHERE case_id=%u AND kind='decide' "
                         "ORDER BY version DESC LIMIT 1) WHERE id=%u",r.staff,r.id,rid))) goto done;
    }
    status=0;
done:
    sqlite3_finalize(q);
    return status;
}

static uint16_t identify(sqlite3 *db,const form *f,record *r,uint32_t now) {
    unsigned scopes=(f->trade!=0)+(f->item!=0)+(f->thread!=0);
    if (scopes!=1 || !*f->fact || !*f->note || f->case_id ||
        (f->block && !f->thread)) return MCM_STATUS_INVALID_MESSAGE;
    uint32_t item=f->item,buyer=0,seller=0,thread=f->thread;
    sqlite3_stmt *q;
    if (f->trade) q=query(db,"SELECT c.item,c.buyer,c.seller,c.id FROM order_terms t JOIN conversation c ON c.id=t.thread WHERE t.id=%u AND %u IN(c.buyer,c.seller)",f->trade,f->actor);
    else if (thread) q=query(db,"SELECT item,buyer,seller,id FROM conversation WHERE id=%u AND %u IN(buyer,seller)",thread,f->actor);
    else q=query(db,"SELECT id,0,seller,0 FROM catalog WHERE id=%u AND state IN(%u,%u)",
                 item,MCM_ITEM_AVAILABLE,MCM_ITEM_RESERVED);
    int rc=sqlite3_step(q);
    if (rc==SQLITE_ROW) { item=sqlite3_column_int64(q,0); buyer=sqlite3_column_int64(q,1); seller=sqlite3_column_int64(q,2); thread=sqlite3_column_int64(q,3); }
    sqlite3_finalize(q);
    if (rc!=SQLITE_ROW) return rc==SQLITE_DONE?MCM_STATUS_NOT_FOUND:MCM_STATUS_INTERNAL_ERROR;
    sqlite3_int64 meeting=f->trade?value(query(db,"SELECT version FROM meeting WHERE trade=%u",f->trade)):0;
    if (meeting<0) return MCM_STATUS_INTERNAL_ERROR;
    record scope={.trade=f->trade,.item=item,.thread=thread,.seller=seller,.buyer=buyer};
    sqlite3_int64 id=fact_case(db,&scope,f->fact,(uint32_t)meeting,0);
    if (id<=0) return MCM_STATUS_INTERNAL_ERROR;
    if (value(query(db,"SELECT count(*) FROM incident WHERE id=%lld AND staff=%u",id,f->actor))!=0) return MCM_STATUS_FORBIDDEN;
    if (!source(db,(uint32_t)id,f->actor)) {
        sqlite3_int64 retry_at=campus_incident_quota(db,f->actor,now);
        if (retry_at<0) return MCM_STATUS_INTERNAL_ERROR;
        if (retry_at) return MCM_STATUS_INCIDENT_LIMIT;
    }
    if (finish(query(db,"INSERT OR IGNORE INTO incident_source VALUES(%lld,%u,%u)",id,f->actor,now))) return MCM_STATUS_INTERNAL_ERROR;
    if (f->block && campus_contact_set_block(db,f->actor,f->actor==seller?buyer:seller,1)) return MCM_STATUS_INTERNAL_ERROR;
    return load(db,(uint32_t)id,r);
}

/* Moderation may temporarily own the off-shelf transition. A seller can withdraw
 * independently during the hold; only a stock transition owned by this desk is reversible. */
static uint16_t release_item(sqlite3 *db,market_store *s,market_store **candidate,const record *r) {
    sqlite3_int64 held=value(query(db,"SELECT count(*) FROM incident_hold WHERE item=%u",r->item));
    sqlite3_int64 others=value(query(db,"SELECT count(*) FROM incident WHERE id<>%u AND item=%u AND effect=%u",r->id,r->item,UNLIST));
    if (held<0 || others<0) return MCM_STATUS_INTERNAL_ERROR;
    if (!held || others) return 0;
    if (finish(query(db,"DELETE FROM incident_hold WHERE item=%u",r->item))) return MCM_STATUS_INTERNAL_ERROR;
    sqlite3_int64 withdrawn=value(query(db,"SELECT count(*) FROM manual_unlist WHERE item=%u",r->item));
    if (withdrawn<0) return MCM_STATUS_INTERNAL_ERROR;
    if (withdrawn) return 0;
    if (!*candidate) {
        *candidate=malloc(sizeof **candidate);
        if (!*candidate) return MCM_STATUS_INTERNAL_ERROR;
        **candidate=*s;
    }
    for(size_t i=0;i<s->item_count;i++) {
        mcm_item *item=&(*candidate)->items[i];
        if (item->item_id==r->item && item->state==MCM_ITEM_OFF_SHELF) {
            item->state=MCM_ITEM_AVAILABLE;
            return campus_stage_core(s,*candidate,0)<0?MCM_STATUS_INTERNAL_ERROR:0;
        }
    }
    return 0;
}
static uint16_t apply_effect(sqlite3 *db,const form *f,record *r,market_store *s,market_store **candidate,uint32_t effect,uint32_t now) {
    if (effect!=NONE) {
        if (!party(r,f->target) || !*f->basis || !word(f->cites)) return MCM_STATUS_INVALID_MESSAGE;
        if ((effect==BAN || effect==CORRECT || effect==UNLIST) && f->until<=now) return MCM_STATUS_INVALID_MESSAGE;
        /* A sanction must identify corroborating material beyond the initial report.
         * A private order may cite its frozen terms along with a participant's account. */
        sqlite3_int64 verified=0;
        for (size_t i=0;i<CITE_COUNT && word(f->cites+4*i);i++) {
            uint32_t cited=word(f->cites+4*i);
            verified+=value(query(db,"SELECT count(*) FROM incident_event e WHERE e.case_id=%u AND e.id=%u AND "
                "(EXISTS(SELECT 1 FROM incident_media m WHERE m.event_id=e.id) OR EXISTS(SELECT 1 FROM incident_message m WHERE m.event_id=e.id AND m.sender=%u) "
                "OR (e.kind IN ('reply','evidence') AND e.actor=%u AND %u<>0 "
                "AND NOT EXISTS(SELECT 1 FROM incident_source u WHERE u.case_id=e.case_id AND u.actor=e.actor)))",r->id,cited,f->target,f->target,r->trade));
        }
        if (verified<=0) return MCM_STATUS_INVALID_STATE;
    }
    if (r->effect==UNLIST && effect!=UNLIST) {
        uint16_t status=release_item(db,s,candidate,r);
        if (status) return status;
    }
    if (effect==UNLIST && r->effect!=UNLIST) {
        if (f->target!=r->seller) return MCM_STATUS_INVALID_STATE;
        size_t i=0;
        while (i<s->item_count && s->items[i].item_id!=r->item) i++;
        if (i==s->item_count) return MCM_STATUS_NOT_FOUND;
        if (s->items[i].state==MCM_ITEM_OFF_SHELF && value(query(db,"SELECT count(*) FROM incident_hold WHERE item=%u",r->item))==1) {
            r->effect=effect; r->target=f->target; r->until=f->until; return 0;
        }
        if (s->items[i].state!=MCM_ITEM_AVAILABLE) return MCM_STATUS_INVALID_STATE;
        *candidate=malloc(sizeof **candidate);
        if (!*candidate) return MCM_STATUS_INTERNAL_ERROR;
        **candidate=*s;
        (*candidate)->items[i].state=MCM_ITEM_OFF_SHELF;
        market_invalidate_offers(*candidate,r->item);
        if (campus_stage_core(s,*candidate,0)<0 ||
            finish(query(db,"DELETE FROM manual_unlist WHERE item=%u",r->item)) ||
            finish(query(db,"INSERT INTO incident_hold VALUES(%u)",r->item))) return MCM_STATUS_INTERNAL_ERROR;
    }
    r->effect=effect; r->until=effect==NONE?0:f->until; r->target=effect==NONE?0:f->target;
    return 0;
}

static uint16_t transition(sqlite3 *db,const form *f,record *r,market_store *s,market_store **candidate,uint32_t now) {
    if (f->op==FILE_REPORT) return 0;
    int involved=visible_party(db,r,f->actor) || source(db,r->id,f->actor);
    int staff=reviewer(db,r,f->actor);
    if (!involved && !staff) return MCM_STATUS_NOT_FOUND;
    if (f->version!=r->version) return MCM_STATUS_CONFLICT;
    switch (f->op) {
    case CLAIM:
        if (!staff) return MCM_STATUS_FORBIDDEN;
        if (r->staff && r->staff!=f->actor) return MCM_STATUS_CONFLICT;
        if (r->state!=QUEUED && r->state!=APPEALED) return MCM_STATUS_INVALID_STATE;
        r->staff=f->actor;
        if (r->state==QUEUED) r->state=CLAIMED;
        break;
    case REPLY: case EVIDENCE:
        if (!involved) return MCM_STATUS_FORBIDDEN;
        if (!*f->note && !*f->media) return MCM_STATUS_INVALID_MESSAGE;
        if (r->state==ARCHIVED || r->state==NEGOTIATING) {
            r->state=NEGOTIATING; r->waiting=f->actor==r->seller?r->buyer:r->seller;
        }
        if ((r->state==AWAITING || r->state==APPEALED) && r->waiting==f->actor) {
            if (r->state==AWAITING) r->state=CLAIMED;
            r->waiting=0;
        }
        break;
    case APPEAL:
        if (!involved || !party(r,f->actor)) return MCM_STATUS_FORBIDDEN;
        if (!*f->note || (r->state!=DECIDED && r->state!=REVIEWED)) return MCM_STATUS_INVALID_STATE;
        r->state=APPEALED;
        /* If another eligible staff member exists, require them to take the review. */
        for(uint32_t id=1;id<=MCM_USER_MAX;id++)
            if (id!=r->decision_staff && reviewer(db,r,id)) { r->staff=0; break; }
        break;
    default:
        if (!staff || r->staff!=f->actor) return MCM_STATUS_FORBIDDEN;
        if (!*f->note) return MCM_STATUS_INVALID_MESSAGE;
        if (f->op==NOTIFY || f->op==REQUEST) {
            if (!party(r,f->target) && !source(db,r->id,f->target)) return MCM_STATUS_FORBIDDEN;
            if (f->op==REQUEST) {
                if (r->state!=CLAIMED && r->state!=AWAITING && r->state!=APPEALED) return MCM_STATUS_INVALID_STATE;
                if (r->state!=APPEALED) r->state=AWAITING;
                r->waiting=f->target;
            }
            break;
        }
        if (!*f->basis) return MCM_STATUS_INVALID_MESSAGE;
        if (f->op==DECIDE) {
            if (r->state!=CLAIMED && r->state!=AWAITING) return MCM_STATUS_INVALID_STATE;
            if (f->outcome<NONE || f->outcome>BAN) return MCM_STATUS_INVALID_MESSAGE;
            r->state=DECIDED; r->decision_staff=f->actor; r->waiting=0;
            return apply_effect(db,f,r,s,candidate,f->outcome,now);
        }
        if (r->state!=APPEALED || f->outcome<UPHOLD || f->outcome>CHANGE) return MCM_STATUS_INVALID_STATE;
        r->state=REVIEWED; r->waiting=0;
        if (f->outcome==UPHOLD) break;
        if (f->outcome==CHANGE && !f->replacement) return MCM_STATUS_INVALID_MESSAGE;
        return apply_effect(db,f,r,s,candidate,f->outcome==REVOKE?NONE:f->replacement,now);
    }
    return 0;
}
static uint16_t append_event(sqlite3 *db,market_store *s,form *f,uint8_t *out,market_store **next) {
    uint32_t now=move_now();
    if (f->duration_seconds) {
        if (f->duration_seconds>UINT32_MAX-now) return MCM_STATUS_INVALID_MESSAGE;
        f->until=now+f->duration_seconds;
    }
    record r;
    uint16_t status=f->op==FILE_REPORT?identify(db,f,&r,now):load(db,f->case_id,&r);
    if (status) return status;
    if (f->op==FILE_REPORT && f->trade && !*f->media && !f->message_count && !strcmp(f->fact,f->note)) {
        sqlite3_stmt *q=query(db,"SELECT id,version,state FROM incident_event WHERE case_id=%u AND kind='handoff' AND actor=%u AND note=%Q ORDER BY id LIMIT 1",r.id,f->actor,f->note);
        int rc=sqlite3_step(q);
        if (rc==SQLITE_ROW) {
            put(out,r.id); put(out+4,(uint32_t)sqlite3_column_int64(q,1)); put(out+8,(uint32_t)sqlite3_column_int64(q,0));
            out[12]=(uint8_t)sqlite3_column_int(q,2);
        }
        sqlite3_finalize(q);
        if (rc!=SQLITE_DONE) return rc==SQLITE_ROW?0:MCM_STATUS_INTERNAL_ERROR;
    }
    if (f->op==CLAIM && r.state==APPEALED && !r.staff && r.decision_staff==f->actor) return MCM_STATUS_FORBIDDEN;
    uint32_t prior_effect=r.effect,prior_target=r.target;
    status=transition(db,f,&r,s,next,now);
    if (status) return status;
    if (r.version==UINT32_MAX) return MCM_STATUS_RESOURCE_LIMIT;
    r.version++;
    if (finish(query(db,"UPDATE incident SET state=%u,version=%u,staff=%u,decision_staff=%u,waiting=%u,"
        "due=CASE WHEN %u THEN %lld WHEN %u=0 THEN 0 ELSE due END,effect=%u,target=%u,until_at=%u WHERE id=%u",
        r.state,r.version,r.staff,r.decision_staff,r.waiting,f->op==REQUEST,(sqlite3_int64)now+config("MCM_INCIDENT_REMINDER",172800),
        r.waiting,r.effect,r.target,r.until,r.id))) return MCM_STATUS_INTERNAL_ERROR;
    if (finish(query(db,"INSERT INTO incident_event(case_id,version,kind,actor,note,target,outcome,replacement,until_at,basis,single_review,created,state)"
        "VALUES(%u,%u,%Q,%u,%Q,%u,%Q,%Q,%u,%Q,%u,%u,%u)",r.id,r.version,kinds[f->op],f->actor,f->note,f->target,
        outcomes[f->outcome],outcomes[f->replacement],f->until,f->basis,f->op==REVIEW && r.decision_staff==f->actor,now,r.state)))
        return MCM_STATUS_INTERNAL_ERROR;
    uint32_t eid=(uint32_t)sqlite3_last_insert_rowid(db);
    for (unsigned i=0;i<f->message_count;i++) {
        if (!r.thread || !party(&r,f->actor)) return MCM_STATUS_FORBIDDEN;
        uint32_t id=word(f->messages+4*i);
        sqlite3_stmt *quote=query(db,"INSERT INTO incident_message(event_id,message,sender,body,created) "
            "SELECT %u,m.id,m.sender,m.body,t.created FROM message m LEFT JOIN message_clock t ON t.message=m.id "
            "WHERE m.thread=%u AND m.id=%u AND length(m.body)=256 AND substr(m.body,1,1)<>x'01'",eid,r.thread,id);
        if (finish(quote)) return MCM_STATUS_INTERNAL_ERROR;
        if (sqlite3_changes(db)!=1) return MCM_STATUS_FORBIDDEN;
    }
    for (size_t i=0;i<MEDIA_COUNT;i++) {
        const char *ref=(const char *)f->media+i*33;
        if (*ref) {
            status=campus_media_cite(db,f->actor,r.trade,r.item,r.id,eid,ref);
            if (status) return status;
        }
    }
    for(size_t i=0;i<CITE_COUNT;i++) {
        uint32_t id=word(f->cites+4*i);
        if (!id) continue;
        if (value(query(db,"SELECT COUNT(*) FROM incident_event WHERE case_id=%u AND id=%u AND id<%u",r.id,id,eid))!=1)
            return MCM_STATUS_INVALID_MESSAGE;
        if (finish(query(db,"INSERT INTO incident_citation VALUES(%u,%u)",eid,id))) return MCM_STATUS_INVALID_MESSAGE;
    }
    if (r.state==NEGOTIATING && (f->op==REPLY || f->op==EVIDENCE)) {
        if (finish(query(db,"UPDATE incident SET due=%lld WHERE id=%u",(sqlite3_int64)now+config("MCM_INCIDENT_REMINDER",172800),r.id)) ||
            finish(query(db,"UPDATE incident_negotiation SET archive_at=%lld WHERE case_id=%u",
                         (sqlite3_int64)now+config("MCM_INCIDENT_ARCHIVE",1209600),r.id))) return MCM_STATUS_INTERNAL_ERROR;
    }
    if (f->op==CLAIM || f->op==DECIDE) {
        if (finish(query(db,"UPDATE safety_report SET staff=%u,decision=coalesce(%Q,decision) WHERE id IN "
                         "(SELECT report_id FROM safety_link WHERE case_id=%u)",r.staff,f->op==DECIDE?f->note:NULL,r.id)) ||
            finish(query(db,"INSERT INTO safety_access(report,staff,action) SELECT report_id,%u,%Q FROM safety_link WHERE case_id=%u",
                         f->actor,f->op==CLAIM?"claim":"decide",r.id))) return MCM_STATUS_INTERNAL_ERROR;
        /* Maintain the historical order endpoint's view in this same transaction. */
        if (finish(query(db,"INSERT INTO case_assignment(trade,version,staff,decision) "
                "SELECT trade,escalation_version,%u,%Q FROM incident_negotiation WHERE case_id=%u AND escalation_version>0 "
                "ON CONFLICT(trade,version) DO UPDATE SET staff=excluded.staff,decision=coalesce(excluded.decision,case_assignment.decision)",
                f->actor,f->op==DECIDE?f->note:NULL,r.id))) return MCM_STATUS_INTERNAL_ERROR;
    }
    if (audit(db,r.id,f->actor,kinds[f->op],NULL) || notices(db,&r,f,eid)) return MCM_STATUS_INTERNAL_ERROR;
    if (f->op==REVIEW && prior_effect>NONE && (r.effect!=prior_effect || r.target!=prior_target)) {
        if (r.version==UINT32_MAX) return MCM_STATUS_RESOURCE_LIMIT;
        r.version++;
        if (finish(query(db,"UPDATE incident SET version=%u WHERE id=%u",r.version,r.id)) ||
            finish(query(db,"INSERT INTO incident_event(case_id,version,kind,actor,target,note,basis,created,state) "
                         "VALUES(%u,%u,'release',%u,%u,%Q,%Q,%u,%u)",r.id,r.version,f->actor,prior_target,f->note,f->basis,now,r.state))) return MCM_STATUS_INTERNAL_ERROR;
        uint32_t release=(uint32_t)sqlite3_last_insert_rowid(db);
        if (both(db,&r,release)) return MCM_STATUS_INTERNAL_ERROR;
    }
    put(out,r.id); put(out+4,r.version); put(out+8,eid); out[12]=(uint8_t)r.state;
    return 0;
}

uint16_t campus_incident_tick(market_store *s) {
    sqlite3 *db=s->runtime->db;
    uint32_t now=move_now();
    market_store *candidate=NULL;
    sqlite3_stmt *q=query(db,"SELECT id FROM incident WHERE (until_at>0 AND until_at<=%u) OR (due>0 AND due<=%u) UNION ALL SELECT case_id FROM incident_negotiation WHERE archive_at>0 AND archive_at<=%u LIMIT 1",now,now,now);
    sqlite3_int64 id=value(q);
    if (!id) return 0;
    if (id<0 || sqlite3_exec(db,"BEGIN IMMEDIATE",NULL,NULL,NULL)!=SQLITE_OK) return MCM_STATUS_INTERNAL_ERROR;
    while (id>0) {
        record r;
        if (load(db,(uint32_t)id,&r) || r.version==UINT32_MAX) break;
        int expired=r.until && r.until<=now;
        int awaiting=value(query(db,"SELECT count(*) FROM incident WHERE id=%u AND due>0 AND due<=%u",r.id,now))==1;
        int archive=!expired && !awaiting;
        const char *kind=expired?"release":(archive?"archive":"reminder");
        if (archive) r.state=ARCHIVED;
        uint32_t target=expired?r.target:r.waiting;
        if (finish(query(db,"INSERT INTO incident_event(case_id,version,kind,actor,target,created,state) VALUES(%u,%u,%Q,0,%u,%u,%u)",
                         r.id,r.version+1,kind,target,now,r.state))) break;
        uint32_t eid=(uint32_t)sqlite3_last_insert_rowid(db);
        if (expired && r.effect==UNLIST && release_item(db,s,&candidate,&r)) break;
        if ((expired || archive)?both(db,&r,eid):deliver(db,eid,target)) break;
        if (archive && (finish(query(db,"UPDATE incident SET state=%u,waiting=0 WHERE id=%u",ARCHIVED,r.id)) ||
                        finish(query(db,"UPDATE incident_negotiation SET archive_at=0 WHERE case_id=%u",r.id)))) break;
        if (finish(query(db,expired?"UPDATE incident SET until_at=0,effect=1,target=0,version=version+1 WHERE id=%u":
                                      "UPDATE incident SET due=0,version=version+1 WHERE id=%u",r.id))) break;
        id=value(query(db,"SELECT id FROM incident WHERE (until_at>0 AND until_at<=%u) OR (due>0 AND due<=%u) UNION ALL SELECT case_id FROM incident_negotiation WHERE archive_at>0 AND archive_at<=%u LIMIT 1",now,now,now));
    }
    if (id==0 && sqlite3_exec(db,"COMMIT",NULL,NULL,NULL)==SQLITE_OK) {
        if (candidate) { *s=*candidate; campus_refresh_badges(s); }
        free(candidate); return 0;
    }
    free(candidate);
    sqlite3_exec(db,"ROLLBACK",NULL,NULL,NULL);
    return MCM_STATUS_INTERNAL_ERROR;
}
uint16_t campus_publish_guard(sqlite3 *db,uint32_t actor) {
    sqlite3_int64 restricted=value(query(db,"SELECT count(*) FROM incident WHERE target=%u AND effect=%u AND until_at>%u",actor,BAN,move_now()));
    return restricted<0?MCM_STATUS_INTERNAL_ERROR:(restricted?MCM_STATUS_FORBIDDEN:0);
}
static uint16_t write_case(market_store *s,uint32_t actor,const uint8_t *p,size_t length,uint8_t *out) {
    form f;
    if (parse(p,actor,length,&f)<0) return MCM_STATUS_INVALID_MESSAGE;
    sqlite3 *db=s->runtime->db;
    if (sqlite3_exec(db,"BEGIN IMMEDIATE",NULL,NULL,NULL)!=SQLITE_OK) return MCM_STATUS_INTERNAL_ERROR;
    market_store *candidate=NULL;
    uint16_t status=MCM_STATUS_INTERNAL_ERROR;
    sqlite3_stmt *q=query(db,"SELECT input,result FROM incident_receipt WHERE actor=%u AND nonce=?1",actor);
    sqlite3_bind_blob(q,1,p,16,SQLITE_STATIC);
    int rc=sqlite3_step(q);
    if (rc==SQLITE_ROW) {
        if (sqlite3_column_bytes(q,1)!=RESULT_SIZE) goto done;
        if (sqlite3_column_bytes(q,0)!=(int)length || memcmp(sqlite3_column_blob(q,0),p,length)) { status=MCM_STATUS_CONFLICT; goto done; }
        memcpy(out,sqlite3_column_blob(q,1),RESULT_SIZE); status=0; goto done;
    }
    if (rc!=SQLITE_DONE) goto done;
    sqlite3_finalize(q); q=NULL;
    if (f.op==FILE_REPORT) {
        q=query(db,"SELECT DISTINCT result FROM incident_receipt WHERE actor=%u AND substr(input,17)=?1",actor);
        sqlite3_bind_blob(q,1,p+16,(int)length-16,SQLITE_STATIC);
        while ((rc=sqlite3_step(q))==SQLITE_ROW) {
            if (sqlite3_column_bytes(q,0)!=RESULT_SIZE) goto done;
            const uint8_t *original=sqlite3_column_blob(q,0);
            sqlite3_int64 stale=f.trade?value(query(db,"SELECT EXISTS(SELECT 1 FROM safety_link l JOIN safety_report r ON r.id=l.report_id "
                "WHERE l.case_id=%u AND r.version<>coalesce((SELECT version FROM meeting WHERE trade=%u),0))",word(original),f.trade)):0;
            if (stale<0) goto done;
            if (!stale) { memcpy(out,original,RESULT_SIZE); break; }
        }
        if (rc!=SQLITE_DONE && rc!=SQLITE_ROW) goto done;
        sqlite3_finalize(q); q=NULL;
    }
    if (rc!=SQLITE_ROW) {
        status=append_event(db,s,&f,out,&candidate);
        if (status) goto done;
    }
    status=MCM_STATUS_INTERNAL_ERROR;
    q=query(db,"INSERT INTO incident_receipt VALUES(%u,?1,?2,?3)",actor);
    sqlite3_bind_blob(q,1,p,16,SQLITE_STATIC);
    sqlite3_bind_blob(q,2,p,(int)length,SQLITE_STATIC);
    sqlite3_bind_blob(q,3,out,RESULT_SIZE,SQLITE_STATIC);
    if (sqlite3_step(q)!=SQLITE_DONE) goto done;
    sqlite3_finalize(q); q=NULL;
    if (sqlite3_exec(db,"COMMIT",NULL,NULL,NULL)!=SQLITE_OK) goto done;
    if (candidate) { *s=*candidate; campus_refresh_badges(s); }
    free(candidate);
    return 0;
done:
    sqlite3_finalize(q);
    sqlite3_exec(db,"ROLLBACK",NULL,NULL,NULL);
    free(candidate);
    return status;
}

/* Legacy desk clients submit up to 1000 Unicode characters and the old
 * after-sale version. Resolve that version to the current incident transaction. */
static uint16_t legacy_desk(market_store *s,uint32_t actor,const uint8_t *p,size_t length) {
    if (length<10 || length>4010 || p[length-1] || memchr(p+9,0,length-10)) return MCM_STATUS_INVALID_MESSAGE;
    uint32_t tid=word(p),version=word(p+4),op=p[8]&127u;
    int safety=(p[8]&128u)!=0;
    const char *note=(const char *)p+9;
    if ((op!=CLAIM && op!=DECIDE) || (op==CLAIM && *note) || (op==DECIDE && !*note)) return MCM_STATUS_INVALID_MESSAGE;
    sqlite3 *db=s->runtime->db;
    if (sqlite3_exec(db,"BEGIN IMMEDIATE",NULL,NULL,NULL)!=SQLITE_OK) return MCM_STATUS_INTERNAL_ERROR;
    uint16_t status=MCM_STATUS_INTERNAL_ERROR;
    sqlite3_stmt *q=safety?query(db,"SELECT l.case_id,r.version,r.staff,r.decision FROM safety_link l JOIN safety_report r ON r.id=l.report_id WHERE r.id=%u",tid):
        query(db,"SELECT n.case_id,n.escalation_version,a.staff,a.decision FROM incident_negotiation n "
        "LEFT JOIN case_assignment a ON a.trade=n.trade AND a.version=n.escalation_version WHERE n.trade=%u AND n.escalation_version>0",tid);
    int rc=sqlite3_step(q);
    if (rc!=SQLITE_ROW) { if(rc==SQLITE_DONE) status=MCM_STATUS_NOT_FOUND; goto done; }
    uint32_t cid=sqlite3_column_int64(q,0),original=sqlite3_column_int64(q,1);
    record r;
    status=load(db,cid,&r);
    if (status) goto done;
    if (!reviewer(db,&r,actor)) { status=safety && party(&r,actor)?MCM_STATUS_NOT_FOUND:MCM_STATUS_FORBIDDEN; goto done; }
    if (op==DECIDE && r.staff!=actor) { status=MCM_STATUS_FORBIDDEN; goto done; }
    if (version!=original) { status=MCM_STATUS_CONFLICT; goto done; }
    if (op==CLAIM && r.staff && r.staff!=actor) { status=MCM_STATUS_CONFLICT; goto done; }
    if (op==CLAIM && r.staff==actor) { status=0; goto done; }
    const char *decision=(const char *)sqlite3_column_text(q,3);
    if (op==DECIDE && decision) { status=strcmp(note,decision)?MCM_STATUS_CONFLICT:0; goto done; }
    sqlite3_finalize(q); q=NULL;
    const uint8_t empty[MEDIA_COUNT*33+CITE_COUNT*4]={0};
    form f={.actor=actor,.op=op,.case_id=cid,.version=r.version,.outcome=op==DECIDE?NONE:0,.fact="",.note=note,
            .basis=op==DECIDE?"原订单协商记录":"",.media=empty,.cites=empty};
    uint8_t out[RESULT_SIZE];
    market_store *next=NULL;
    status=append_event(db,s,&f,out,&next);
    free(next);
    if (!status && sqlite3_exec(db,"COMMIT",NULL,NULL,NULL)==SQLITE_OK) return 0;
    if (!status) status=MCM_STATUS_INTERNAL_ERROR;
done:
    sqlite3_finalize(q);
    sqlite3_exec(db,"ROLLBACK",NULL,NULL,NULL);
    return status;
}

uint16_t campus_incident(market_store *s,uint32_t actor,const mcm_header *h,const uint8_t *p,uint8_t *out,size_t *n) {
    sqlite3 *db=s->runtime->db;
    switch(h->message_type) {
    case MCM_MSG_INCIDENT_LEGACY:
        return legacy_desk(s,actor,p,h->payload_length);
    case MCM_MSG_INCIDENT_ACTION:
        if (h->payload_length<FORM_SIZE || h->payload_length>FORM_SIZE+1+4*CITE_COUNT) return MCM_STATUS_INVALID_MESSAGE;
        *n=RESULT_SIZE;
        return write_case(s,actor,p,h->payload_length,out);
    case MCM_MSG_INCIDENT_SYNC:
        if (h->payload_length) return MCM_STATUS_INVALID_MESSAGE;
        /* Quota reset time is computed from the same clock and parameters as filing. */
        {
            sqlite3_int64 reset=campus_incident_quota(db,actor,move_now());
            if (reset<0) return MCM_STATUS_INTERNAL_ERROR;
            put(out,(uint32_t)reset); *n=4;
        }
        return 0;
    case MCM_MSG_INCIDENT_READ:
        if (h->payload_length!=4) return MCM_STATUS_INVALID_MESSAGE;
        if (finish(query(db,"UPDATE incident_notice SET read_at=coalesce(read_at,%u) WHERE event_id=%u AND recipient=%u",move_now(),word(p),actor)))
            return MCM_STATUS_INTERNAL_ERROR;
        return sqlite3_changes(db)?0:MCM_STATUS_NOT_FOUND;
    default: return MCM_STATUS_INVALID_MESSAGE;
    }
}
