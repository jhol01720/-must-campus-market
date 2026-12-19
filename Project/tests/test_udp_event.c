#include "udp_event.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static void crc(uint8_t *w) {
    uint32_t c = mcm_udp_crc32(w, 96);
    w[96] = (uint8_t)(c>>24); w[97] = (uint8_t)(c>>16);
    w[98] = (uint8_t)(c>>8); w[99] = (uint8_t)c;
}
static void bad(const uint8_t *w, size_t n, mcm_udp_result expected) {
    mcm_udp_event out, before;
    memset(&out, 0xa5, sizeof out); memcpy(&before, &out, sizeof out);
    assert(mcm_udp_decode(w, n, &out) == expected);
    assert(!memcmp(&out, &before, sizeof out));
}
int main(int argc, char **argv) {
    uint8_t w[4096], copy[4096];
    mcm_udp_event e = {0}, d;
    if (argc == 3 && !strcmp(argv[1], "--decode")) {
        size_t n = strlen(argv[2])/2;
        if (strlen(argv[2])%2 || n > sizeof w) return 2;
        for (size_t i=0; i<n; ++i) {
            unsigned x;
            if (sscanf(argv[2]+2*i, "%2x", &x) != 1) return 2;
            w[i] = (uint8_t)x;
        }
        mcm_udp_result r = mcm_udp_decode(w, n, &d);
        puts(mcm_udp_result_name(r));
        if (r == MCM_UDP_OK) {
            assert(mcm_udp_encode(&d, copy, sizeof copy) == MCM_UDP_OK);
            for (size_t i=0; i<MCM_UDP_EVENT_SIZE; ++i) printf("%02x", copy[i]);
            putchar('\n');
        }
        return 0;
    }
    assert(argc == 1);
    assert(mcm_udp_crc32((const uint8_t *)"123456789", 9) == UINT32_C(0xcbf43926));
    assert(mcm_udp_crc32(NULL, 0) == 0);
    e.type=1; e.event_id=1; e.item_id=2; e.seller_id=3; e.price_cents=1;
    strcpy(e.title, "中文");
    assert(mcm_udp_encode(&e, w, sizeof w) == MCM_UDP_OK);
    assert(mcm_udp_decode(w, 100, &d) == MCM_UDP_OK);
    assert(d.item_id == 2 && !strcmp(d.title, "中文"));
    assert(mcm_udp_decode(NULL, 0, &d) == MCM_UDP_ARGUMENT);
    assert(mcm_udp_decode(w, 100, NULL) == MCM_UDP_ARGUMENT);
    assert(mcm_udp_encode(NULL, w, 100) == MCM_UDP_ARGUMENT);
    assert(mcm_udp_encode(&e, NULL, 100) == MCM_UDP_ARGUMENT);
    assert(mcm_udp_decode((const uint8_t *)&d, 100, &d) == MCM_UDP_ARGUMENT);
    assert(mcm_udp_encode(&e, (uint8_t *)&e, sizeof e) == MCM_UDP_ARGUMENT);
    for (size_t n=0; n<sizeof w; ++n) if (n != 100) bad(w, n, MCM_UDP_LENGTH);
    for (size_t n=0; n<100; ++n) {
        memset(copy, 0x5a, sizeof copy);
        assert(mcm_udp_encode(&e, copy, n) == MCM_UDP_LENGTH);
        for (size_t i=0; i<sizeof copy; ++i) assert(copy[i] == 0x5a);
    }
    for (size_t i=8; i<100; ++i) {
        memcpy(copy, w, 100); copy[i] ^= 1; bad(copy, 100, MCM_UDP_CHECKSUM);
    }
    memcpy(copy,w,100); copy[0]=0; bad(copy,100,MCM_UDP_MAGIC);
    memcpy(copy,w,100); copy[4]=2; bad(copy,100,MCM_UDP_VERSION);
    memcpy(copy,w,100); copy[5]=0; bad(copy,100,MCM_UDP_TYPE);
    memcpy(copy,w,100); copy[7]=99; bad(copy,100,MCM_UDP_LENGTH);
    const unsigned zero_offsets[] = {8,12,20,28};
    for (size_t i=0; i<4; ++i) {
        memcpy(copy,w,100); memset(copy+zero_offsets[i],0,4); crc(copy);
        bad(copy,100,MCM_UDP_FIELDS);
    }
    const char *invalid[] = {"", " ", "　", "\033", "\xc0\xaf", "\xed\xa0\x80", "\xf4\x90\x80\x80", "\xe4\xb8"};
    for (size_t i=0; i<sizeof invalid/sizeof *invalid; ++i) {
        memset(e.title,0,sizeof e.title); strcpy(e.title,invalid[i]);
        memset(copy,0x5a,sizeof copy);
        assert(mcm_udp_encode(&e,copy,sizeof copy) == MCM_UDP_FIELDS);
        for (size_t j=0; j<sizeof copy; ++j) assert(copy[j]==0x5a);
    }
    memset(e.title,'x',63); e.title[63]=0; e.price_cents=9999999;
    e.event_id=UINT32_MAX; e.item_id=UINT32_MAX;
    for (uint8_t type=1; type<=3; ++type) {
        e.type=type; e.trade_id=type==1?0:UINT32_MAX; e.buyer_id=type==1?0:4;
        assert(mcm_udp_encode(&e,w,100)==MCM_UDP_OK);
        assert(mcm_udp_decode(w,100,&d)==MCM_UDP_OK && d.type==type);
    }
    e.price_cents=10000000; assert(mcm_udp_encode(&e,w,100)==MCM_UDP_FIELDS);
    e.price_cents=1; e.buyer_id=e.seller_id;
    assert(mcm_udp_encode(&e,w,100)==MCM_UDP_FIELDS);
    e.type=99; assert(mcm_udp_encode(&e,w,100)==MCM_UDP_TYPE);
    uint16_t p=123;
    const char *ports[]={"", "0", "65536", "-1", "+1", " 1", "1x", "999999999999999999999", "１２"};
    for (size_t i=0;i<sizeof ports/sizeof *ports;++i) {
        assert(mcm_udp_parse_port(ports[i],&p)==-1 && p==123);
    }
    assert(mcm_udp_parse_port(NULL,&p)==-1);
    assert(mcm_udp_parse_port("1",NULL)==-1);
    assert(mcm_udp_parse_port("00001",&p)==0 && p==1);
    assert(mcm_udp_parse_port("65535",&p)==0 && p==65535);
    assert(!strcmp(mcm_udp_type_name(2),"RESERVED"));
    assert(!strcmp(mcm_udp_type_name(99),"UNKNOWN"));
    assert(!strcmp(mcm_udp_result_name((mcm_udp_result)99),"UNKNOWN"));
    puts("PASS UDP codec: lengths, CRC, fields, UTF-8, atomic outputs, overlap, ports");
    return 0;
}
