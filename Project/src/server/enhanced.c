#include "enhanced.h"
#include "market_runtime.h"
#include "session.h"
#include <strings.h>
#include <stdlib.h>
#include <string.h>

static uint32_t u32(const uint8_t *p) { return (uint32_t)p[0]<<24|(uint32_t)p[1]<<16|(uint32_t)p[2]<<8|p[3]; }
static void p32(uint8_t *p,uint32_t v) { p[0]=(uint8_t)(v>>24);p[1]=(uint8_t)(v>>16);p[2]=(uint8_t)(v>>8);p[3]=(uint8_t)v; }
static int zero(const uint8_t *p,size_t n) { for(size_t i=0;i<n;i++) if(p[i]) return 0; return 1; }
static int ref_valid(const uint8_t *p) { for(size_t i=0;i<32;i++) if(!((p[i]>='0'&&p[i]<='9')||(p[i]>='a'&&p[i]<='f'))) return 0; return p[32]==0; }
static mcm_image_ref *image_ref(market_store *s,const char *ref) { for(size_t i=0;i<s->enhanced.image_count;i++) if(!strcmp(s->enhanced.images[i].ref,ref)) return &s->enhanced.images[i]; return NULL; }
static const mcm_item *item_ref(const market_store *s,uint32_t id) { for(size_t i=0;i<s->item_count;i++) if(s->items[i].item_id==id) return &s->items[i]; return NULL; }
static void wish_wire(const mcm_wish *v,uint8_t *p) { memset(p,0,84);p32(p,v->rule_id);p32(p+4,v->user_id);p32(p+8,v->max_price);p32(p+12,v->start_item_id);p[16]=v->enabled;memcpy(p+20,v->keywords,64); }
static void notice_wire(const mcm_notice *v,uint8_t *p) { memset(p,0,80);p32(p,v->notification_id);p32(p+4,v->user_id);p32(p+8,v->item_id);p[12]=v->closed;p[13]=v->count;for(size_t i=0;i<16;i++)p32(p+16+4*i,v->rules[i]); }
int wish_keyword_valid(const uint8_t *p) {
    uint8_t raw[324]={0};mcm_post_item_request q;int nonspace=0;
    memcpy(raw,p,64);p32(raw+320,1);
    if(mcm_decode_post_item_request(raw,sizeof raw,&q)!=MCM_CODEC_OK)return 0;
    for(size_t i=0;i<strlen(q.title);i++)if(q.title[i]!=' ')nonspace=1;
    return nonspace;
}
static unsigned char lower(unsigned char c){return c>='A'&&c<='Z'?(unsigned char)(c+32):c;}
static int contains(const char *text,const char *token,size_t n){
    size_t len=strlen(text);
    for(size_t i=0;i+n<=len;i++){size_t j=0;while(j<n&&lower((unsigned char)text[i+j])==lower((unsigned char)token[j]))j++;if(j==n)return 1;}
    return 0;
}
int wish_matches_item(const mcm_wish *w,const mcm_item *item,uint32_t price){
    const char *p=w->keywords;
    if(w->max_price && (!price || price>w->max_price))return 0;
    while(*p){const char *begin;while(*p==' ')p++;begin=p;while(*p&&*p!=' ')p++;if(p>begin&&!contains(item->title,begin,(size_t)(p-begin))&&!contains(item->description,begin,(size_t)(p-begin)))return 0;}
    return 1;
}
uint16_t enhanced_match(market_store *s,const mcm_item *item){
    mcm_notice pending[MCM_USER_MAX]={{0}};size_t count=0;mcm_enhanced *e=&s->enhanced;
    for(size_t i=0;i<e->wish_count;i++){
        mcm_wish *w=&e->wishes[i];size_t j;
        if(!w->enabled || item->item_id<=w->start_item_id || w->user_id==item->seller_id ||
           !wish_matches_item(w,item,item->price_cents))continue;
        for(j=0;j<count;j++)if(pending[j].user_id==w->user_id)break;
        if(j==count){if(count==MCM_USER_MAX)return MCM_STATUS_RESOURCE_LIMIT;pending[j].user_id=w->user_id;pending[j].item_id=item->item_id;count++;}
        if(pending[j].count>=16)return MCM_STATUS_RESOURCE_LIMIT;
        pending[j].rules[pending[j].count++]=w->rule_id;
    }
    if(e->notice_count+count>MCM_MAX_NOTICES||count>UINT32_MAX-e->last_notice_id)return MCM_STATUS_RESOURCE_LIMIT;
    for(size_t i=0;i<count;i++){pending[i].notification_id=++e->last_notice_id;e->notices[e->notice_count++]=pending[i];}
    if(count)e->revision++;
    return 0;
}
int enhanced_type(uint8_t t){return t==MCM_MSG_AGREE_LISTED || t==MCM_MSG_REGISTER || (t>=0x30&&t<=0x34)||(t>=0x40&&t<=0x44)||(t>=MCM_MSG_WEB_OFFER&&t<=MCM_MSG_THREAD_TERMS);}
static uint16_t frame(const mcm_header *h,const uint8_t *body,size_t n,uint8_t *out,size_t cap,size_t *size){
    mcm_header reply=*h;if(cap<16+n)return MCM_STATUS_INTERNAL_ERROR;reply.flags=1;reply.payload_length=(uint32_t)n;
    if(mcm_encode_header(&reply,out,cap)!=MCM_CODEC_OK)return MCM_STATUS_INTERNAL_ERROR;
    memcpy(out+16,body,n);*size=16+n;return 0;
}
uint16_t enhanced_dispatch(market_store *s,uint32_t user,const mcm_header *h,const uint8_t *p,uint8_t *out,size_t cap,size_t *size){
    uint8_t body[4096]={0};size_t n=0;mcm_enhanced *e=&s->enhanced;uint32_t id;size_t at;
    if(cap<MCM_MAX_FRAME_SIZE)return MCM_STATUS_INTERNAL_ERROR;
    if(h->message_type==MCM_MSG_REGISTER) {
        mcm_login_request credentials;
        if(mcm_decode_login_request(p,h->payload_length,&credentials)!=MCM_CODEC_OK)
            return MCM_STATUS_INVALID_MESSAGE;
        if(user) return MCM_STATUS_ALREADY_AUTHENTICATED;
        uint16_t status=account_create(s,&credentials,&id);
        if(status) return status;
        p32(body,id);
        return frame(h,body,4,out,cap,size);
    }
    if(h->message_type>=MCM_MSG_WEB_OFFER)return deal_dispatch(s,user,h,p,out,cap,size);
    /* Legacy dispatch validates shape before authentication. Keep that ordering. */
    {size_t expected=0;
     switch(h->message_type){
     case 0x30:case 0x32:case 0x34:expected=33;break;
     case 0x31:expected=h->payload_length==428 ? 428 : 424;break;
     case MCM_MSG_LIST_ENHANCED:
         expected=h->payload_length==9 ? 9 : 8;
         if (expected==9 && p[8]!=1) return MCM_STATUS_INVALID_MESSAGE;
         break;
     case 0x41:case 0x42:case 0x43:expected=8;break;
     case 0x40:expected=68;break;
     case 0x44:expected=4;break;
     default:return MCM_STATUS_INVALID_MESSAGE;
     }
     if(h->payload_length!=expected)return MCM_STATUS_INVALID_MESSAGE;
    }
    if(!user)return MCM_STATUS_UNAUTHORIZED;
    switch(h->message_type){
    case MCM_MSG_IMAGE_REGISTER:
    case MCM_MSG_IMAGE_DISCARD:
    case MCM_MSG_IMAGE_INFO:{
        mcm_image_ref *r;
        if(h->payload_length!=33||!ref_valid(p))return MCM_STATUS_INVALID_MESSAGE;
        r=image_ref(s,(const char *)p);
        if(h->message_type==MCM_MSG_IMAGE_REGISTER){
            if(r&&r->user_id!=user)return MCM_STATUS_FORBIDDEN;
            if(!r){if(e->image_count==MCM_MAX_IMAGES)return MCM_STATUS_RESOURCE_LIMIT;r=&e->images[e->image_count++];memset(r,0,sizeof *r);memcpy(r->ref,p,33);r->user_id=user;e->revision++;}
        }else if(!r)return MCM_STATUS_NOT_FOUND;
        if(h->message_type==MCM_MSG_IMAGE_DISCARD){
            if(r->user_id!=user)return MCM_STATUS_FORBIDDEN;
            if(r->item_id)return MCM_STATUS_INVALID_STATE;
            at=(size_t)(r-e->images);memmove(r,r+1,(e->image_count-at-1)*sizeof *r);e->image_count--;memset(&e->images[e->image_count],0,sizeof *r);e->revision++;
        }else{
            if(!r->item_id&&r->user_id!=user)return MCM_STATUS_FORBIDDEN;
            p32(body,r->user_id);p32(body+4,r->item_id);n=8;
        }
        break;
    }
    case MCM_MSG_POST_PHOTOS:{
        mcm_image_ref *refs[3]={NULL};
        mcm_item item={.price_cents=u32(p+320)};
        if (h->payload_length==428) {
            item.expected_max_cents=u32(p+424);
            if (item.price_cents && !item.expected_max_cents) return MCM_STATUS_INVALID_MESSAGE;
        } else if (!item.price_cents) return MCM_STATUS_INVALID_MESSAGE;
        int campus=s->runtime && s->runtime->db;
        if(p[324]>3 || (campus && !p[324]))return MCM_STATUS_INVALID_MESSAGE;
        for(size_t i=0;i<3;i++){
            const uint8_t *ref=p+325+33*i;
            if(i>=p[324]){if(!zero(ref,33))return MCM_STATUS_INVALID_MESSAGE;continue;}
            if(!ref_valid(ref))return MCM_STATUS_INVALID_MESSAGE;
            refs[i]=image_ref(s,(const char *)ref);
            if(!refs[i])return MCM_STATUS_NOT_FOUND;
            if(refs[i]->user_id!=user)return MCM_STATUS_FORBIDDEN;
            if(refs[i]->item_id)return MCM_STATUS_INVALID_STATE;
            if(campus){
                if(!s->runtime->verified_media)return MCM_STATUS_INTERNAL_ERROR;
                uint16_t status=s->runtime->verified_media(s->runtime->db,user,refs[i]->ref);
                if(status)return status;
            }
            for(size_t j=0;j<i;j++)if(refs[i]==refs[j])return MCM_STATUS_INVALID_MESSAGE;
        }
        memcpy(item.title,p,64);
        memcpy(item.description,p+64,256);
        uint16_t status=market_publish_item(s,user,h,&item,out,cap,size);
        if(status)return status;
        for(size_t i=0;i<p[324];i++){refs[i]->item_id=item.item_id;refs[i]->position=(uint8_t)i;}
        if(p[324])e->revision++;
        out[5]=MCM_MSG_POST_PHOTOS;return 0;
    }
    case MCM_MSG_LIST_ENHANCED:{
        mcm_list_items_request q;
        int all_prices=h->payload_length==9;
        if(mcm_decode_list_items_request(p,MCM_LIST_ITEMS_REQUEST_SIZE,&q)!=MCM_CODEC_OK||q.limit>8)return MCM_STATUS_INVALID_MESSAGE;
        n=8;
        for(size_t i=0;i<s->item_count;i++){
            const mcm_item *item=&s->items[i];size_t count;
            if(!all_prices && (!item->price_cents || item->expected_max_cents))continue;
            if(item->item_id<=q.after_id||(q.state_filter&&item->state!=q.state_filter))continue;
            if(body[5]==q.limit){p32(body,u32(body+n-436));break;}
            if(mcm_encode_ext_item(item,body+n,336)!=MCM_CODEC_OK)return MCM_STATUS_INTERNAL_ERROR;
            count=0;
            for(size_t j=0;j<e->image_count;j++)if(e->images[j].item_id==item->item_id){if(count==3)return MCM_STATUS_INTERNAL_ERROR;memcpy(body+n+337+33*e->images[j].position,e->images[j].ref,33);count++;}
            body[n+336]=(uint8_t)count;body[5]++;n+=436;
        }
        break;
    }
    case MCM_MSG_WISH_CREATE:{
        mcm_wish *w;size_t count=0;
        if(h->payload_length!=68||!wish_keyword_valid(p)||u32(p+64)>MCM_PRICE_MAX_CENTS)return MCM_STATUS_INVALID_MESSAGE;
        for(size_t i=0;i<e->wish_count;i++)if(e->wishes[i].user_id==user)count++;
        if(count>=16||e->wish_count>=MCM_MAX_WISHES||e->last_rule_id==UINT32_MAX)return MCM_STATUS_RESOURCE_LIMIT;
        w=&e->wishes[e->wish_count++];memset(w,0,sizeof *w);w->rule_id=++e->last_rule_id;w->user_id=user;w->enabled=1;w->start_item_id=s->last_item_id;w->max_price=u32(p+64);memcpy(w->keywords,p,64);e->revision++;wish_wire(w,body);n=84;break;
    }
    case MCM_MSG_WISH_ENABLE:{
        mcm_wish *w=NULL;
        if(h->payload_length!=8||p[4]>1||!zero(p+5,3))return MCM_STATUS_INVALID_MESSAGE;
        id=u32(p);for(size_t i=0;i<e->wish_count;i++)if(e->wishes[i].rule_id==id)w=&e->wishes[i];
        if(!w)return MCM_STATUS_NOT_FOUND;
        if(w->user_id!=user)return MCM_STATUS_FORBIDDEN;
        if(w->enabled!=p[4]){w->enabled=p[4];if(w->enabled)w->start_item_id=s->last_item_id;e->revision++;}
        wish_wire(w,body);n=84;break;
    }
    case MCM_MSG_WISH_LIST:
    case MCM_MSG_NOTICE_LIST:{
        uint16_t limit;uint32_t last=0;size_t count=h->message_type==MCM_MSG_WISH_LIST?e->wish_count:e->notice_count;
        if(h->payload_length!=8||p[7]||p[6]>1||(h->message_type==MCM_MSG_WISH_LIST&&p[6]))return MCM_STATUS_INVALID_MESSAGE;
        id=u32(p);limit=(uint16_t)((unsigned)p[4]*256+p[5]);if(!limit||limit>10)return MCM_STATUS_INVALID_MESSAGE;n=8;
        for(size_t i=0;i<count;i++){
            uint32_t rid,owner;size_t len;
            if(h->message_type==MCM_MSG_WISH_LIST){rid=e->wishes[i].rule_id;owner=e->wishes[i].user_id;len=84;}
            else{rid=e->notices[i].notification_id;owner=e->notices[i].user_id;len=80;if(!p[6]&&e->notices[i].closed)continue;}
            if(rid<=id||owner!=user)continue;
            if(body[5]==limit){p32(body,last);break;}
            if(h->message_type==MCM_MSG_WISH_LIST)wish_wire(&e->wishes[i],body+n);else notice_wire(&e->notices[i],body+n);
            body[5]++;last=rid;n+=len;
        }
        break;
    }
    case MCM_MSG_NOTICE_CLOSE:{
        mcm_notice *v=NULL;if(h->payload_length!=4)return MCM_STATUS_INVALID_MESSAGE;
        id=u32(p);for(size_t i=0;i<e->notice_count;i++)if(e->notices[i].notification_id==id)v=&e->notices[i];
        if(!v)return MCM_STATUS_NOT_FOUND;
        if(v->user_id!=user)return MCM_STATUS_FORBIDDEN;
        if(!v->closed){v->closed=1;e->revision++;}notice_wire(v,body);n=80;break;
    }
    default:return MCM_STATUS_INVALID_MESSAGE;
    }
    return frame(h,body,n,out,cap,size);
}
size_t enhanced_wire_size(const market_store *s){const mcm_enhanced *e=&s->enhanced;if(e->image_count>MCM_MAX_IMAGES||e->wish_count>MCM_MAX_WISHES||e->notice_count>MCM_MAX_NOTICES||e->message_count>MCM_MAX_MESSAGES||e->account_count>MCM_LOCAL_ACCOUNTS)return SIZE_MAX;
    size_t extra=e->has_deals ? s->offer_count+4+MCM_MESSAGE_WIRE_SIZE*e->message_count : 0;
    if(e->account_count) extra+=4+MCM_ACCOUNT_WIRE_SIZE*e->account_count;
    if(e->has_negotiation) extra+=4*s->offer_count;
    return (extra||e->image_count||e->last_rule_id||e->last_notice_id)?20+44*e->image_count+84*e->wish_count+80*e->notice_count+extra:0;}
int enhanced_encode(const market_store *s,uint8_t *p,size_t n){
    const mcm_enhanced *e=&s->enhanced;size_t at=20;
    if(n!=enhanced_wire_size(s))return -1;
    if(!n)return 0;
    p32(p,(uint32_t)e->image_count);p32(p+4,(uint32_t)e->wish_count);p32(p+8,(uint32_t)e->notice_count);p32(p+12,e->last_rule_id);p32(p+16,e->last_notice_id);
    for(size_t i=0;i<e->image_count;i++,at+=44){memset(p+at,0,44);memcpy(p+at,e->images[i].ref,33);p[at+33]=e->images[i].position;p32(p+at+36,e->images[i].user_id);p32(p+at+40,e->images[i].item_id);}
    for(size_t i=0;i<e->wish_count;i++,at+=84)wish_wire(&e->wishes[i],p+at);
    for(size_t i=0;i<e->notice_count;i++,at+=80)notice_wire(&e->notices[i],p+at);
    if(e->has_deals){
        memcpy(p+at,e->agreements,s->offer_count); at+=s->offer_count;
        p32(p+at,(uint32_t)e->message_count); at+=4;
        for(size_t i=0;i<e->message_count;i++,at+=MCM_MESSAGE_WIRE_SIZE){
            const mcm_message *m=&e->messages[i];
            p32(p+at,m->offer_id); p32(p+at+4,m->sender_id);
            memcpy(p+at+8,m->nonce,16); memcpy(p+at+24,m->text,256);
        }
    }
    if(e->has_negotiation)
        for(size_t i=0;i<s->offer_count;i++,at+=4) p32(p+at,e->price_versions[i]);
    if(e->account_count) {
        p32(p+at,(uint32_t)e->account_count); at+=4;
        for(size_t i=0;i<e->account_count;i++,at+=MCM_ACCOUNT_WIRE_SIZE) {
            const mcm_local_account *a=&e->accounts[i];
            memcpy(p+at,a->username,16); memcpy(p+at+16,a->salt,16); memcpy(p+at+32,a->verifier,32);
        }
    }
    return 0;
}
/* Decode checks structural/relational invariants before publishing a candidate. */
int enhanced_decode(market_store *s,const uint8_t *p,size_t n,unsigned version){
    mcm_enhanced *e=&s->enhanced;size_t at=20;uint32_t last=0;unsigned image_counts[MCM_MAX_ITEMS]={0};unsigned user_wishes[MCM_USER_MAX+1]={0};uint32_t seen[MCM_USER_MAX][(MCM_MAX_ITEMS+31)/32]={{0}};
    if(!n)return 0;
    if(n<20||u32(p)>MCM_MAX_IMAGES||u32(p+4)>MCM_MAX_WISHES||u32(p+8)>MCM_MAX_NOTICES)return -1;
    e->image_count=u32(p);e->wish_count=u32(p+4);e->notice_count=u32(p+8);e->last_rule_id=u32(p+12);e->last_notice_id=u32(p+16);
    size_t base=20+44*e->image_count+84*e->wish_count+80*e->notice_count;
    if(version<3 ? n!=base : n<base+s->offer_count+4)return -1;
    for(size_t i=0;i<e->image_count;i++,at+=44){
        mcm_image_ref *r=&e->images[i];const mcm_item *item;
        if(!ref_valid(p+at)||p[at+33]>2||!zero(p+at+34,2))return -1;
        memcpy(r->ref,p+at,33);r->position=p[at+33];r->user_id=u32(p+at+36);r->item_id=u32(p+at+40);
        if(!r->user_id||r->user_id>MCM_USER_MAX)return -1;
        for(size_t j=0;j<i;j++)if(!strcmp(r->ref,e->images[j].ref))return -1;
        item=item_ref(s,r->item_id);
        if(r->item_id){
            unsigned bit=1u<<r->position;
            if(!item||item->seller_id!=r->user_id||(image_counts[item-s->items]&bit))return -1;
            image_counts[item-s->items]|=bit;
        } else if(r->position)return -1;
    }
    for(size_t i=0;i<s->item_count;i++)if(image_counts[i]&&image_counts[i]!=1&&image_counts[i]!=3&&image_counts[i]!=7)return -1;
    for(size_t i=0;i<e->wish_count;i++,at+=84){mcm_wish *w=&e->wishes[i];
        w->rule_id=u32(p+at);w->user_id=u32(p+at+4);w->max_price=u32(p+at+8);w->start_item_id=u32(p+at+12);w->enabled=p[at+16];memcpy(w->keywords,p+at+20,64);
        if(w->rule_id<=last||!w->user_id||w->user_id>MCM_USER_MAX||++user_wishes[w->user_id]>16||w->enabled>1||w->max_price>MCM_PRICE_MAX_CENTS||w->start_item_id>s->last_item_id||!zero(p+at+17,3)||!wish_keyword_valid(p+at+20))return -1;
        last=w->rule_id;
    }
    if(last>e->last_rule_id)return -1; /* Deletions preserve the ID high-water mark. */
    last=0;
    for(size_t i=0;i<e->notice_count;i++,at+=80){mcm_notice *v=&e->notices[i];const mcm_item *item;
        v->notification_id=u32(p+at);v->user_id=u32(p+at+4);v->item_id=u32(p+at+8);v->closed=p[at+12];v->count=p[at+13];item=item_ref(s,v->item_id);
        if(v->notification_id<=last||!v->user_id||v->user_id>MCM_USER_MAX||!item||item->seller_id==v->user_id||v->closed>1||!v->count||v->count>16||!zero(p+at+14,2))return -1;
        for(size_t j=0;j<16;j++){v->rules[j]=u32(p+at+16+4*j);if(j>=v->count){if(v->rules[j])return -1;}else{int found=0;for(size_t k=0;k<e->wish_count;k++)if(e->wishes[k].rule_id==v->rules[j]&&e->wishes[k].user_id==v->user_id)found=1;if(!found||(j&&v->rules[j]<=v->rules[j-1]))return -1;}}
        {size_t index=(size_t)(item-s->items);uint32_t bit=UINT32_C(1)<<(index%32);if(seen[v->user_id-1][index/32]&bit)return -1;seen[v->user_id-1][index/32]|=bit;}
        last=v->notification_id;
    }
    if(last>e->last_notice_id)return -1; /* Deletions preserve the ID high-water mark. */
    if(version<3)return 0;
    e->has_deals=1;
    for(size_t i=0;i<s->offer_count;i++){
        uint8_t flags=p[at++];
        if((flags && (flags<4 || flags>7)) || (flags==7 && s->offers[i].state!=MCM_OFFER_ACCEPTED))return -1;
        e->agreements[i]=flags;
    }
    e->message_count=u32(p+at); at+=4;
    size_t records=e->message_count*MCM_MESSAGE_WIRE_SIZE+(version>=4?4*s->offer_count:0);
    if(e->message_count>MCM_MAX_MESSAGES || (version<5 ? n-at!=records : n-at<records+4))return -1;
    for(size_t i=0;i<e->message_count;i++,at+=MCM_MESSAGE_WIRE_SIZE){
        mcm_message *m=&e->messages[i];
        m->offer_id=u32(p+at); m->sender_id=u32(p+at+4);
        memcpy(m->nonce,p+at+8,16); memcpy(m->text,p+at+24,256);
        const mcm_offer *o=NULL;
        for(size_t j=0;j<s->offer_count;j++)if(s->offers[j].offer_id==m->offer_id){o=&s->offers[j];break;}
        const mcm_item *item=o?item_ref(s,o->item_id):NULL;
        if(!item || (m->sender_id!=o->buyer_id && m->sender_id!=item->seller_id) ||
           zero(m->nonce,16) || !deal_text_valid(p+at+24))return -1;
    }
    if(version>=4){
        e->has_negotiation=1;
        for(size_t i=0;i<s->offer_count;i++,at+=4) {
            e->price_versions[i]=u32(p+at);
            if ((!s->offers[i].price_cents && e->agreements[i]!=MCM_DEAL_MANAGED) ||
                /* A managed inquiry can acquire pickup revisions before its first price. */
                (e->price_versions[i] && !e->agreements[i])) return -1;
        }
    }
    if(version>=5) {
        e->account_count=u32(p+at); at+=4;
        if(!e->account_count || e->account_count>MCM_LOCAL_ACCOUNTS ||
           n-at!=e->account_count*MCM_ACCOUNT_WIRE_SIZE) return -1;
        for(size_t i=0;i<e->account_count;i++,at+=MCM_ACCOUNT_WIRE_SIZE) {
            mcm_local_account *a=&e->accounts[i];
            memcpy(a->username,p+at,16); memcpy(a->salt,p+at+16,16); memcpy(a->verifier,p+at+32,32);
            if(!account_name_valid(a->username) || session_name_reserved(a->username)) return -1;
            for(size_t j=0;j<i;j++)
                if(!strcasecmp(e->accounts[j].username,a->username)) return -1;
        }
    }
    return 0;
}
