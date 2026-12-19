#include "campus_db.h"
#include "campus_move_deals.h"
#include "enhanced.h"
#include <string.h>

enum { SET_MEETING=1, CONFIRM_MEETING=2 };
enum { PLACE_SIZE=256, TIME_SIZE=16, MEETING_SIZE=9+PLACE_SIZE+TIME_SIZE };

typedef struct {
    uint32_t version;
    uint8_t area, buyer_confirmed, seller_confirmed, changed_place, changed_time;
    char place[PLACE_SIZE], time[TIME_SIZE+1];
} meeting;

static uint32_t read32(const uint8_t *p) {
    return (uint32_t)p[0]<<24 | (uint32_t)p[1]<<16 | (uint32_t)p[2]<<8 | p[3];
}

static int decimal(const uint8_t *p, size_t count) {
    int value=0;
    for (size_t i=0;i<count;i++) {
        if (p[i]<'0' || p[i]>'9') return -1;
        value=value*10+(p[i]-'0');
    }
    return value;
}

/* Local civil time is independent of the host timezone. */
static int valid_time(const uint8_t *p) {
    if (p[4]!='-' || p[7]!='-' || p[10]!='T' || p[13]!=':') return 0;
    int year=decimal(p,4), month=decimal(p+5,2), day=decimal(p+8,2);
    int hour=decimal(p+11,2), minute=decimal(p+14,2);
    const int days[]={31,28,31,30,31,30,31,31,30,31,30,31};
    if (year<1 || month<1 || month>12) return 0;
    int leap=month==2 && year%4==0 && (year%100!=0 || year%400==0);
    return day>=1 && day<=days[month-1]+leap && hour>=0 && hour<24 && minute>=0 && minute<60;
}

static int load_meeting(sqlite3 *db, uint32_t trade, meeting *m) {
    sqlite3_stmt *q=NULL;
    const char *sql="SELECT version,area,place,time,buyer_confirmed,seller_confirmed,changed_place,changed_time "
                    "FROM meeting WHERE trade=?";
    if (sqlite3_prepare_v2(db,sql,-1,&q,NULL)!=SQLITE_OK) return -1;
    sqlite3_bind_int64(q,1,trade);
    int rc=sqlite3_step(q);
    if (rc==SQLITE_ROW) {
        int place_size=sqlite3_column_bytes(q,2);
        if (place_size<=0 || place_size>=PLACE_SIZE || sqlite3_column_bytes(q,3)!=TIME_SIZE)
            rc=SQLITE_CORRUPT;
        else {
            m->version=(uint32_t)sqlite3_column_int64(q,0);
            m->area=(uint8_t)sqlite3_column_int(q,1);
            memcpy(m->place,sqlite3_column_text(q,2),(size_t)place_size);
            memcpy(m->time,sqlite3_column_text(q,3),TIME_SIZE);
            m->buyer_confirmed=(uint8_t)sqlite3_column_int(q,4);
            m->seller_confirmed=(uint8_t)sqlite3_column_int(q,5);
            m->changed_place=(uint8_t)sqlite3_column_int(q,6);
            m->changed_time=(uint8_t)sqlite3_column_int(q,7);
        }
    }
    sqlite3_finalize(q);
    return rc==SQLITE_ROW || rc==SQLITE_DONE ? 0 : -1;
}

static int store_meeting(sqlite3 *db, uint32_t trade, const meeting *m) {
    const char *sql="INSERT INTO meeting(trade,version,area,place,time,buyer_confirmed,seller_confirmed,"
                    "changed_place,changed_time) VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(trade) DO UPDATE SET "
                    "version=excluded.version,area=excluded.area,place=excluded.place,time=excluded.time,"
                    "buyer_confirmed=excluded.buyer_confirmed,seller_confirmed=excluded.seller_confirmed,"
                    "changed_place=excluded.changed_place,changed_time=excluded.changed_time";
    sqlite3_stmt *q=NULL;
    if (sqlite3_prepare_v2(db,sql,-1,&q,NULL)!=SQLITE_OK) return -1;
    sqlite3_bind_int64(q,1,trade); sqlite3_bind_int64(q,2,m->version); sqlite3_bind_int(q,3,m->area);
    sqlite3_bind_text(q,4,m->place,-1,SQLITE_STATIC); sqlite3_bind_text(q,5,m->time,TIME_SIZE,SQLITE_STATIC);
    sqlite3_bind_int(q,6,m->buyer_confirmed); sqlite3_bind_int(q,7,m->seller_confirmed);
    sqlite3_bind_int(q,8,m->changed_place); sqlite3_bind_int(q,9,m->changed_time);
    int rc=sqlite3_step(q);
    sqlite3_finalize(q);
    return rc==SQLITE_DONE ? 0 : -1;
}

static uint16_t update_meeting(sqlite3 *db, const mcm_trade *trade, uint32_t actor, const uint8_t *p, meeting *m) {
    if (read32(p+4)!=m->version) return MCM_STATUS_CONFLICT;
    if (p[8]==SET_MEETING) {
        const uint8_t *place=p+10, *time=place+PLACE_SIZE;
        if (p[9]<1 || p[9]>3 || !mcm_nonblank_single_line(place,PLACE_SIZE) || !valid_time(time))
            return MCM_STATUS_INVALID_MESSAGE;
        uint16_t status=campus_move_meeting_time(db,trade->trade_id,time);
        if (status) return status;
        int place_changed=p[9]!=m->area || memcmp(place,m->place,PLACE_SIZE)!=0;
        int time_changed=memcmp(time,m->time,TIME_SIZE)!=0;
        if (!place_changed && !time_changed) return 0;
        if (m->version==UINT32_MAX) return MCM_STATUS_RESOURCE_LIMIT;
        m->version++;
        m->area=p[9];
        memcpy(m->place,place,PLACE_SIZE); memcpy(m->time,time,TIME_SIZE);
        m->changed_place=(uint8_t)place_changed; m->changed_time=(uint8_t)time_changed;
        m->buyer_confirmed=m->seller_confirmed=0;
    } else {
        if (!m->version) return MCM_STATUS_INVALID_STATE;
        uint8_t *confirmed=actor==trade->buyer_id ? &m->buyer_confirmed : &m->seller_confirmed;
        if (*confirmed) return 0;
        *confirmed=1;
    }
    return store_meeting(db,trade->trade_id,m)<0 ? MCM_STATUS_INTERNAL_ERROR : 0;
}

uint16_t campus_meeting(market_store *s, uint32_t user, const mcm_header *h, const uint8_t *p,
                        uint8_t *out, size_t *n) {
    int writing=h->message_type==MCM_MSG_MEETING_ACTION;
    if (writing) {
        if (h->payload_length<9 ||
            !((p[8]==SET_MEETING && h->payload_length==10+PLACE_SIZE+TIME_SIZE) ||
              (p[8]==CONFIRM_MEETING && h->payload_length==9))) return MCM_STATUS_INVALID_MESSAGE;
    } else if (h->payload_length!=4) return MCM_STATUS_INVALID_MESSAGE;
    const mcm_trade *trade=NULL;
    uint32_t id=read32(p);
    for (size_t i=0;i<s->trade_count;i++) {
        if (s->trades[i].trade_id==id) { trade=&s->trades[i]; break; }
    }
    if (!trade || (user!=trade->buyer_id && user!=trade->seller_id)) return MCM_STATUS_NOT_FOUND;
    if (writing && trade->state!=MCM_TRADE_RESERVED) return MCM_STATUS_INVALID_STATE;

    sqlite3 *db=s->runtime->db;
    meeting m={0};
    if (writing && sqlite3_exec(db,"BEGIN IMMEDIATE",NULL,NULL,NULL)!=SQLITE_OK)
        return MCM_STATUS_INTERNAL_ERROR;
    uint16_t status=load_meeting(db,id,&m)<0 ? MCM_STATUS_INTERNAL_ERROR : 0;
    if (writing) {
        if (!status) status=update_meeting(db,trade,user,p,&m);
        if (!status && sqlite3_exec(db,"COMMIT",NULL,NULL,NULL)!=SQLITE_OK)
            status=MCM_STATUS_INTERNAL_ERROR;
        if (status) sqlite3_exec(db,"ROLLBACK",NULL,NULL,NULL);
    }
    if (status) return status;
    out[0]=(uint8_t)(m.version>>24); out[1]=(uint8_t)(m.version>>16);
    out[2]=(uint8_t)(m.version>>8); out[3]=(uint8_t)m.version;
    out[4]=m.area; out[5]=m.buyer_confirmed; out[6]=m.seller_confirmed;
    out[7]=m.changed_place; out[8]=m.changed_time;
    memcpy(out+9,m.place,PLACE_SIZE); memcpy(out+9+PLACE_SIZE,m.time,TIME_SIZE);
    *n=MEETING_SIZE;
    return 0;
}
