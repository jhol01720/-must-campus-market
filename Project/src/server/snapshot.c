#include "snapshot.h"
#include "enhanced.h"
#include "session.h"
#include "udp_event.h"
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

static uint32_t get32(const uint8_t *p) {
    return (uint32_t)p[0]<<24 | (uint32_t)p[1]<<16 | (uint32_t)p[2]<<8 | p[3];
}
static void put32(uint8_t *p, uint32_t v) {
    p[0]=(uint8_t)(v>>24); p[1]=(uint8_t)(v>>16); p[2]=(uint8_t)(v>>8); p[3]=(uint8_t)v;
}
static int invalid(void) { errno = EINVAL; return -1; }
#define FIND(name, plural, id) \
static const mcm_##name *find_##name(const market_store *s, uint32_t v) { \
    size_t lo=0, hi=s->name##_count; \
    while (lo<hi) { size_t m=lo+(hi-lo)/2; if (s->plural[m].id<v) lo=m+1; else hi=m; } \
    return lo<s->name##_count && s->plural[lo].id==v ? &s->plural[lo] : NULL; \
}
FIND(item, items, item_id)
FIND(offer, offers, offer_id)
FIND(trade, trades, trade_id)
#undef FIND

static int valid(const market_store *s) {
    uint8_t wire[MCM_ITEM_WIRE_SIZE];
    uint32_t events=0, last=0;
    unsigned linked[MCM_MAX_ITEMS]={0}, cancelled[MCM_MAX_ITEMS]={0};
    uint32_t pending[MCM_MAX_ITEMS][(MCM_USER_MAX+31)/32]={{0}};
    if (s->item_count>MCM_MAX_ITEMS || s->offer_count>MCM_MAX_OFFERS || s->trade_count>MCM_MAX_TRADES) return 0;
    for (size_t i=0; i<s->item_count; ++i) {
        const mcm_item *p=&s->items[i];
        if (mcm_encode_ext_item(p,wire,sizeof wire)!=MCM_CODEC_OK || p->item_id<=last || !account_exists(s,p->seller_id)) return 0;
        last=p->item_id; events++; /* Each original publication emitted NEW_ITEM. */
    }
    if (last!=s->last_item_id) return 0;
    for (size_t i=0; i<s->trade_count; i++) {
        const mcm_trade *trade=&s->trades[i];
        const mcm_item *item=find_item(s,trade->item_id);
        if (!item) return 0;
        events++; /* Each reservation emitted RESERVED, including later cancellations. */
        if (trade->state==MCM_TRADE_COMPLETED) events++;
        if (trade->state==MCM_TRADE_CANCELLED) cancelled[item-s->items]++;
    }
    if (events!=s->last_event_id) return 0;
    last=0;
    for (size_t i=0; i<s->offer_count; ++i) {
        const mcm_offer *o=&s->offers[i];
        const mcm_item *p=find_item(s,o->item_id);
        if (mcm_encode_ext_offer(o,wire,sizeof wire)!=MCM_CODEC_OK || o->offer_id<=last ||
            !p || !account_exists(s,o->buyer_id) || o->buyer_id==p->seller_id) return 0;
        last=o->offer_id;
        if (o->state==MCM_OFFER_INVALIDATED && p->state==MCM_ITEM_AVAILABLE && !cancelled[p-s->items]) return 0;
        if (o->state==MCM_OFFER_PENDING || o->state==MCM_OFFER_INQUIRY) {
            size_t word=(o->buyer_id-1)/32;
            uint32_t bit=UINT32_C(1)<<((o->buyer_id-1)%32);
            size_t index=(size_t)(p-s->items);
            if (p->state!=MCM_ITEM_AVAILABLE || (pending[index][word]&bit)) return 0;
            pending[index][word]|=bit;
        }
        if (o->state==MCM_OFFER_ACCEPTED) {
            const mcm_trade *t=find_trade(s,o->trade_id);
            if (!t || t->offer_id!=o->offer_id) return 0;
        }
    }
    if (last!=s->last_offer_id) return 0;
    last=0;
    for (size_t i=0; i<s->trade_count; ++i) {
        const mcm_trade *t=&s->trades[i];
        const mcm_item *p=find_item(s,t->item_id);
        const mcm_offer *o=find_offer(s,t->offer_id);
        if (mcm_encode_ext_trade(t,wire,sizeof wire)!=MCM_CODEC_OK || t->trade_id<=last || !p || !o ||
            o->state!=MCM_OFFER_ACCEPTED || o->trade_id!=t->trade_id || o->item_id!=t->item_id ||
            o->buyer_id!=t->buyer_id || p->seller_id!=t->seller_id || o->price_cents!=t->price_cents ||
            (t->state!=MCM_TRADE_CANCELLED && (p->state!=t->state || ++linked[p-s->items]!=1))) return 0;
        last=t->trade_id;
    }
    if (last!=s->last_trade_id) return 0;
    for (size_t i=0; i<s->item_count; ++i)
        if (linked[i]!=(unsigned)(s->items[i].state==MCM_ITEM_RESERVED || s->items[i].state==MCM_ITEM_COMPLETED)) return 0;
    return 1;
}

int snapshot_encode(const market_store *s, uint8_t **out, size_t *size) {
    uint8_t *w;
    size_t n, at=48, ext;
    if (!s || !out || !size || !valid(s)) return invalid();
    ext=enhanced_wire_size(s);
    if(ext>MCM_EXTENSION_MAX) return invalid();
    n=48+336*s->item_count+24*s->offer_count+28*s->trade_count+ext;
    w=calloc(1,n);
    if (!w) return -1;
    memcpy(w,"MCMS",4); w[5]=s->enhanced.account_count?5:s->enhanced.has_negotiation?4:s->enhanced.has_deals?3:(ext?2:1); w[7]=48; put32(w+40,(uint32_t)ext);
    put32(w+8,(uint32_t)n); put32(w+12,(uint32_t)s->item_count);
    put32(w+16,(uint32_t)s->offer_count); put32(w+20,(uint32_t)s->trade_count);
    put32(w+24,s->last_item_id); put32(w+28,s->last_offer_id);
    put32(w+32,s->last_trade_id); put32(w+36,s->last_event_id);
    for (size_t i=0;i<s->item_count;++i,at+=336) (void)mcm_encode_ext_item(&s->items[i],w+at,336);
    for (size_t i=0;i<s->offer_count;++i,at+=24) (void)mcm_encode_ext_offer(&s->offers[i],w+at,24);
    for (size_t i=0;i<s->trade_count;++i,at+=28) (void)mcm_encode_ext_trade(&s->trades[i],w+at,28);
    if(enhanced_encode(s,w+at,ext)<0){free(w);return invalid();}
    put32(w+44,mcm_udp_crc32(w,n));
    *out=w; *size=n; return 0;
}

/* Validate all fixed header arithmetic before allocating the wire or candidate. */
static int header_valid(const uint8_t *w, size_t n) {
    uint32_t ic,oc,tc;
    if (n<48 || n>SNAPSHOT_MAX_SIZE || memcmp(w,"MCMS",4) ||
        w[4] || (w[5]<1 || w[5]>5) || w[6] || w[7]!=48 || get32(w+8)!=n ||
        (w[5]==1 && get32(w+40)) || (w[5]>=2 && (get32(w+40)<20 || get32(w+40)>MCM_EXTENSION_MAX))) return 0;
    ic=get32(w+12); oc=get32(w+16); tc=get32(w+20);
    return ic<=MCM_MAX_ITEMS && oc<=MCM_MAX_OFFERS && tc<=MCM_MAX_TRADES &&
        n==48+(size_t)336*ic+(size_t)24*oc+(size_t)28*tc+get32(w+40);
}
int snapshot_decode(const uint8_t *w, size_t n, market_store *out) {
    market_store *s;
    uint8_t *copy;
    uint32_t ic,oc,tc,crc;
    size_t at=48;
    if (!w || !out || !header_valid(w,n)) return invalid();
    ic=get32(w+12); oc=get32(w+16); tc=get32(w+20);
    copy=malloc(n);
    if (!copy) return -1;
    memcpy(copy,w,n); memset(copy+44,0,4); crc=mcm_udp_crc32(copy,n); free(copy);
    if (crc!=get32(w+44)) return invalid();
    s=calloc(1,sizeof *s);
    if (!s) return -1;
    s->item_count=ic; s->offer_count=oc; s->trade_count=tc;
    s->last_item_id=get32(w+24); s->last_offer_id=get32(w+28);
    s->last_trade_id=get32(w+32); s->last_event_id=get32(w+36);
    for (size_t i=0;i<ic;++i,at+=336) if ((w[5]>=4 ? mcm_decode_ext_item : mcm_decode_item)(w+at,336,&s->items[i])!=MCM_CODEC_OK) goto bad;
    for (size_t i=0;i<oc;++i,at+=24) if ((w[5]>=4 ? mcm_decode_ext_offer : mcm_decode_offer)(w+at,24,&s->offers[i])!=MCM_CODEC_OK) goto bad;
    for (size_t i=0;i<tc;++i,at+=28) if ((w[5]>=4 ? mcm_decode_ext_trade : mcm_decode_trade)(w+at,28,&s->trades[i])!=MCM_CODEC_OK) goto bad;
    if (enhanced_decode(s,w+at,n-at,w[5])<0 || !valid(s)) goto bad;
    /* Earlier agree retries could set one consent bit after a plain course
     * reservation. Enhanced reservations required both bits at acceptance. */
    for (size_t i=0;i<tc;i++) {
        const mcm_trade *t=&s->trades[i];
        if (t->state!=MCM_TRADE_RESERVED) continue;
        const mcm_item *item=find_item(s,t->item_id);
        size_t slot=(size_t)(find_offer(s,t->offer_id)-s->offers);
        uint8_t flags=s->enhanced.agreements[slot];
        if (item->price_cents && !item->expected_max_cents && !s->enhanced.price_versions[slot] &&
            (flags==(MCM_DEAL_MANAGED|MCM_BUYER_AGREES) || flags==(MCM_DEAL_MANAGED|MCM_SELLER_AGREES)))
            s->enhanced.agreements[slot]=0;
    }
    for(size_t i=0;i<s->enhanced.image_count;i++) if(!account_exists(s,s->enhanced.images[i].user_id)) goto bad;
    for(size_t i=0;i<s->enhanced.wish_count;i++) if(!account_exists(s,s->enhanced.wishes[i].user_id)) goto bad;
    for(size_t i=0;i<s->enhanced.notice_count;i++) if(!account_exists(s,s->enhanced.notices[i].user_id)) goto bad;
    s->runtime=out->runtime;
    *out=*s; free(s); return 0;
bad:
    free(s); return invalid();
}

int snapshot_load(const char *path, market_store *s) {
    struct stat st;
    uint8_t *w=NULL, header[48];
    size_t at=0, n;
    int fd, result=-1, saved;
    fd=open(path,O_RDONLY|O_NONBLOCK);
    if (fd<0) {
        if (errno!=ENOENT) return -1;
        struct market_runtime *runtime=s->runtime;
        memset(s,0,sizeof *s); s->runtime=runtime; return 0;
    }
    if (fstat(fd,&st)<0) goto done;
    if (!S_ISREG(st.st_mode) || st.st_size<48 || st.st_size>SNAPSHOT_MAX_SIZE) { errno=EINVAL; goto done; }
    n=(size_t)st.st_size;
    while (at<sizeof header) {
        ssize_t count=read(fd,header+at,sizeof header-at);
        if (count<0 && errno==EINTR) continue;
        if (count<=0) { if (!count) errno=EINVAL; goto done; }
        at+=(size_t)count;
    }
    if (!header_valid(header,n)) { errno=EINVAL; goto done; }
    w=malloc(n);
    if (!w) goto done;
    memcpy(w,header,sizeof header);
    while (at<n) {
        ssize_t count=read(fd,w+at,n-at);
        if (count<0 && errno==EINTR) continue;
        if (count<=0) { if (!count) errno=EINVAL; goto done; }
        at+=(size_t)count;
    }
    { uint8_t extra; ssize_t count;
      do { count=read(fd,&extra,1); } while (count<0 && errno==EINTR);
      if (count!=0) { if (count>0) errno=EINVAL; goto done; }
    }
    /* Close before publishing: a close error cannot partially load the store. */
    if (close(fd)<0) { fd=-1; goto done; }
    fd=-1; result=snapshot_decode(w,n,s);
done:
    saved=errno; if (fd>=0) (void)close(fd); free(w); errno=saved; return result;
}

/* Test-only, one-shot failure; absent (including the environment key) in production. */
#ifdef MCM_TEST_PERSISTENCE
static int consumed;
void snapshot_test_fault(const char *point) {
    consumed=0;
    if (point) (void)setenv("MCM_TEST_SNAPSHOT_FAULT",point,1);
    else (void)unsetenv("MCM_TEST_SNAPSHOT_FAULT");
}
#endif
static int fault(const char *point) {
#ifdef MCM_TEST_PERSISTENCE
    const char *wanted=getenv("MCM_TEST_SNAPSHOT_FAULT");
    if (!consumed && wanted && strcmp(wanted,point)==0) {
        consumed=1; errno=EIO; return 1;
    }
#else
    (void)point;
#endif
    return 0;
}
static int parents(char *path) {
    for (char *p=path+1; *p; ++p) if (*p=='/') {
        struct stat st;
        *p=0;
        if (mkdir(path,0700)<0 && errno!=EEXIST) { *p='/'; return -1; }
        if (stat(path,&st)<0) { *p='/'; return -1; }
        if (!S_ISDIR(st.st_mode)) { *p='/'; errno=ENOTDIR; return -1; }
        *p='/';
    }
    return 0;
}
int snapshot_save(const char *path, const market_store *s) {
    uint8_t *w=NULL;
    size_t n;
    char *tmp=NULL;
    FILE *file=NULL;
    int fd=-1, result=-1, saved, created=0;
    if (!path || !*path) return invalid();
    if (snapshot_encode(s,&w,&n)<0) return -1;
    if (strlen(path)>SIZE_MAX-12) { errno=ENAMETOOLONG; goto done; }
    tmp=malloc(strlen(path)+12);
    if (!tmp) goto done;
    strcpy(tmp,path);
    if (parents(tmp)<0) goto done;
    strcat(tmp,".tmp.XXXXXX");
    if (fault("open") || (fd=mkstemp(tmp))<0) goto done;
    created=1;
    if (fchmod(fd,0600)<0) goto done;
    file=fdopen(fd,"wb");
    if (!file) goto done;
    fd=-1;
    if (fault("write")) {
        /* Exercise cleanup of a partially written temporary file. */
        (void)fwrite(w,1,n/2,file); errno=EIO; goto done;
    }
    if (fwrite(w,1,n,file)!=n) { if (!errno) errno=EIO; goto done; }
    if (fault("flush") || fflush(file)!=0) goto done;
    { int injected=fault("close"), closed=fclose(file); file=NULL;
      if (injected || closed!=0) { if (injected) errno=EIO; goto done; }
    }
    if (w[5]>=2) {
        int old=open(path,O_RDONLY); uint8_t old_header[6];
        if(old>=0) {
            ssize_t got=read(old,old_header,sizeof old_header); int close_result=close(old);
            if(got<0 || close_result<0) goto done;
            if(got==6 && !memcmp(old_header,"MCMS\0",5) && old_header[5]>=1 && old_header[5]<w[5]) {
                char suffix[]=".v0.bak";
                suffix[2]=(char)('0'+old_header[5]);
                size_t path_length=strlen(path);
                char *backup=malloc(path_length+sizeof suffix);
                if(!backup) goto done;
                memcpy(backup,path,path_length);
                memcpy(backup+path_length,suffix,sizeof suffix);
                if(link(path,backup)<0 && errno!=EEXIST){free(backup);goto done;}
                free(backup);
            }
        } else if(errno!=ENOENT) goto done;
    }
    if (fault("rename") || rename(tmp,path)<0) goto done;
    result=0;
done:
    saved=errno;
    if (file) (void)fclose(file);
    if (fd>=0) (void)close(fd);
    if (result && created) (void)unlink(tmp);
    free(tmp); free(w); errno=saved; return result;
}
