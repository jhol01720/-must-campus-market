#define _DARWIN_C_SOURCE 1
#include "snapshot.h"
#include "market_runtime.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

static void put32(uint8_t *p, uint32_t v) {
    p[0]=(uint8_t)(v>>24); p[1]=(uint8_t)(v>>16); p[2]=(uint8_t)(v>>8); p[3]=(uint8_t)v;
}
static void crc(uint8_t *w,size_t n) { memset(w+44,0,4); put32(w+44,mcm_udp_crc32(w,n)); }
static market_store *newstore(void) { market_store *s=calloc(1,sizeof *s); assert(s); return s; }
static void fill(market_store *s, size_t count) {
    memset(s,0,sizeof *s);
    for (size_t i=0;i<count;++i) {
        mcm_item *p=&s->items[i];
        uint32_t id=(uint32_t)i+1;
        p->item_id=id; p->seller_id=1; p->price_cents=9999999; p->state=3;
        for (size_t j=0;j<21;++j) memcpy(p->title+j*3,"书",3);
        memset(p->description,'d',255);
        for (size_t j=0;j<8;++j) {
            mcm_offer *o=&s->offers[i*8+j];
            o->offer_id=(uint32_t)(i*8+j+1); o->item_id=id; o->buyer_id=2;
            o->price_cents=1; o->state=j?3:2; o->trade_id=j?0:id;
        }
        s->trades[i]=(mcm_trade){id,id,(uint32_t)(i*8+1),1,2,1,3,1,1};
    }
    s->item_count=s->trade_count=count; s->offer_count=count*8;
    s->last_item_id=s->last_trade_id=(uint32_t)count;
    s->last_offer_id=(uint32_t)(count*8); s->last_event_id=(uint32_t)(count*3);
}
static void roundtrip(market_store *s) {
    market_store *out=newstore(); uint8_t *w=NULL,*again=NULL; size_t n=0,m=0;
    assert(snapshot_encode(s,&w,&n)==0);
    assert(snapshot_decode(w,n,out)==0);
    assert(snapshot_encode(out,&again,&m)==0 && n==m && !memcmp(w,again,n));
    free(again); free(w); free(out);
}
static void reject(const uint8_t *w,size_t n) {
    market_store *s=newstore(), *before=newstore();
    fill(s,2); *before=*s;
    assert(snapshot_decode(w,n,s)<0 && !memcmp(s,before,sizeof *s));
    free(s); free(before);
}
static void codec(void) {
    market_store *s=newstore(); uint8_t *w=NULL,*copy; size_t n;
    roundtrip(s); fill(s,MCM_MAX_ITEMS); roundtrip(s);
    fill(s,2); assert(snapshot_encode(s,&w,&n)==0); copy=malloc(n+1); assert(copy);
    /* Every truncation, plus a trailing byte, must preserve a populated output. */
    for (size_t i=0;i<n;++i) reject(w,i);
    memcpy(copy,w,n); copy[n]=0; reject(copy,n+1);
    const size_t byte_offsets[]={0,4,5,6,7,40,44,48+12,48+13,48+16,48+79,
        48+672+20,48+672+21,48+672+384+24,48+672+384+25,48+672+384+26};
    for (size_t i=0;i<sizeof byte_offsets/sizeof *byte_offsets;++i) {
        memcpy(copy,w,n); copy[byte_offsets[i]]=0xff;
        if (byte_offsets[i]!=44) crc(copy,n);
        reject(copy,n);
    }
    const struct {size_t at; uint32_t value;} mutations[]={
        {8,48},{12,1025},{16,8193},{20,1025},{24,1},{28,1},{32,1},{36,5},
        {48,0},{48+336,1},{48+4,99},{48+8,0},
        {720,0},{744,1},{724,99},{728,1},{732,2},{736,2},
        {1104,0},{1132,1},{1108,99},{1112,2},{1116,3},{1120,3},{1124,2}
    };
    for (size_t i=0;i<sizeof mutations/sizeof *mutations;++i) {
        memcpy(copy,w,n); put32(copy+mutations[i].at,mutations[i].value); crc(copy,n); reject(copy,n);
    }
    /* Individually valid records with impossible complete-store relationships. */
    memcpy(copy,w,n); copy[48+12]=2; put32(copy+36,5); crc(copy,n); reject(copy,n);
    memcpy(copy,w,n); copy[1104+25]=0; crc(copy,n); reject(copy,n);
    free(copy); free(w);
    fill(s,1); s->items[0].state=1; s->trade_count=0; s->last_trade_id=0;
    s->last_event_id=1; s->offers[0].trade_id=0; s->offers[0].state=1;
    s->offers[1].state=1;
    w=(uint8_t *)s; n=123;
    assert(snapshot_encode(s,&w,&n)<0 && w==(uint8_t *)s && n==123);
    s->offers[1].state=3; roundtrip(s);
    s->offers[0].state=4; assert(snapshot_encode(s,&w,&n)<0);
    s->item_count=MCM_MAX_ITEMS+1; assert(snapshot_encode(s,&w,&n)<0);
    free(s);
    puts("PASS snapshot codec: empty, UTF-8/field/capacity bounds, canonical roundtrip, every truncation, CRC/header/IDs/relationships, unchanged outputs");
}
static void request(market_store *s, unsigned action, int fail) {
    uint8_t payload[324]={0}, response[MCM_MAX_FRAME_SIZE], before[sizeof response];
    size_t n=777; int failed=0;
    mcm_udp_event e={0}, old=e;
    mcm_header h={MCM_PROTOCOL_MAGIC,1,0,0,1,4};
    uint32_t user=1; uint16_t status;
    memset(response,0xa5,sizeof response); memcpy(before,response,sizeof response);
    if (action==0) {
        mcm_post_item_request p={"新书","",100};
        assert(mcm_encode_post_item_request(&p,payload,sizeof payload)==MCM_CODEC_OK);
        h.message_type=MCM_MSG_POST_ITEM; h.payload_length=324;
    } else if (action==1) {
        put32(payload,1); put32(payload+4,80); user=3;
        h.message_type=MCM_MSG_MAKE_OFFER; h.payload_length=8;
    } else {
        put32(payload,1);
        h.message_type=action==2?MCM_MSG_REJECT_OFFER:action==3?MCM_MSG_ACCEPT_OFFER:MCM_MSG_CONFIRM_TRADE;
        if (action==5) user=2;
    }
    status=market_execute(s,user,&h,payload,response,sizeof response,&n,&failed,&e);
    assert(status==(fail?9999:0) && failed==fail);
    if (fail) assert(n==777 && !memcmp(response,before,sizeof response) && !memcmp(&e,&old,sizeof e));
}
static void rollback(void) {
    const char *points[]={"open","write","flush","close","rename"};
    char dir[]="/tmp/mcm-snapshot-XXXXXX",path[128];
    market_store *s=newstore(),*before=newstore(),*loaded=newstore();
    market_runtime runtime={.udp_fd=-1,.owner_lock=-1};
    assert(mkdtemp(dir)); snprintf(path,sizeof path,"%s/state",dir); runtime.snapshot_path=path;
    for (size_t point=0;point<5;++point) for (unsigned action=0;action<6;++action) {
        fill(s,1); s->runtime=&runtime;
        s->items[0].state=action>=4?2:1; s->last_event_id=action>=4?2:1;
        s->offers[0].state=action>=4?2:1; s->offers[0].trade_id=action>=4?1:0;
        if (action<4) {s->trade_count=0;s->last_trade_id=0; memset(s->trades,0,sizeof s->trades);}
        else {s->trades[0].state=2;s->trades[0].seller_confirmed=action==5;s->trades[0].buyer_confirmed=0;}
        snapshot_test_fault(NULL); assert(snapshot_save(path,s)==0); *before=*s;
        uint8_t *wire,*again; size_t n,m;
        assert(snapshot_encode(s,&wire,&n)==0);
        snapshot_test_fault(points[point]);
        {   /* Response preparation failure must precede persistence. */
            mcm_header h={MCM_PROTOCOL_MAGIC,1,MCM_MSG_POST_ITEM,0,1,324};
            mcm_post_item_request post={"book","",100};
            uint8_t payload[324],reply[1]={0xa5}; size_t size=99; int failed=1;
            mcm_udp_event event={0};
            assert(mcm_encode_post_item_request(&post,payload,sizeof payload)==MCM_CODEC_OK);
            assert(market_execute(s,1,&h,payload,reply,0,&size,&failed,&event)==9999);
            assert(!failed && size==99 && reply[0]==0xa5 && !memcmp(s,before,sizeof *s));
        }
        request(s,action,1);
        assert(!memcmp(s,before,sizeof *s));
        assert(snapshot_load(path,loaded)==0 && snapshot_encode(loaded,&again,&m)==0);
        assert(n==m && !memcmp(wire,again,n)); free(wire);free(again);
        request(s,action,0); /* One-shot fault consumed, same operation can commit. */
        assert(snapshot_load(path,loaded)==0);
        assert(loaded->last_item_id==s->last_item_id && loaded->last_offer_id==s->last_offer_id &&
               loaded->last_trade_id==s->last_trade_id && loaded->last_event_id==s->last_event_id);
    }
    { FILE *file=fopen(path,"wb"); assert(file); assert(fputs("bad snapshot",file)>=0); assert(fclose(file)==0);
      *before=*s; assert(snapshot_load(path,s)<0 && !memcmp(s,before,sizeof *s)); }
    snapshot_test_fault(NULL); assert(unlink(path)==0 && rmdir(dir)==0);
    free(s);free(before);free(loaded);
    puts("PASS snapshot rollback: 5 faults x 6 writes, whole store and outputs unchanged, old file reload, recovery, no temporary leaks");
}
int main(void) { codec(); rollback(); return 0; }
