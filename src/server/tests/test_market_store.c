#include "market_store.h"

#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static market_store *store, *before;
static uint8_t request[MCM_MAX_PAYLOAD_SIZE], response[MCM_MAX_FRAME_SIZE];
static size_t response_size, checks;
#define CHECK(expr) do { ++checks; assert(expr); } while (0)

static void reset(void) { memset(store, 0, sizeof(*store)); }

static void call(uint8_t type, uint32_t user, size_t length, size_t capacity,
                 uint16_t expected)
{
    mcm_header header = {MCM_PROTOCOL_MAGIC, MCM_PROTOCOL_VERSION,
                        type, MCM_FLAGS_REQUEST, 1, (uint32_t)length};
    uint16_t status;
    memset(response, 0xa5, sizeof(response));
    response_size = 999;
    if (expected != 0) memcpy(before, store, sizeof(*store));
    status = market_dispatch(store, user, &header, request, response, capacity, &response_size);
    CHECK(status == expected);
    if (expected != 0) {
        size_t i;
        CHECK(memcmp(store, before, sizeof(*store)) == 0);
        CHECK(response_size == 999);
        for (i = 0; i < sizeof(response); ++i) assert(response[i] == 0xa5);
    } else {
        mcm_header reply;
        CHECK(mcm_decode_header(response, response_size, &reply) == MCM_CODEC_OK);
        CHECK(reply.message_type == type && reply.flags == MCM_FLAGS_SUCCESS &&
              reply.request_id == 1 && reply.payload_length + MCM_HEADER_SIZE == response_size);
    }
}

static void post(uint16_t expected)
{
    const mcm_post_item_request value = {"中文教材", "", 10000};
    CHECK(mcm_encode_post_item_request(&value, request, sizeof(request)) == MCM_CODEC_OK);
    call(MCM_MSG_POST_ITEM, 1, MCM_POST_ITEM_REQUEST_SIZE, sizeof(response), expected);
}

static void make_offer(uint32_t item, uint32_t buyer, uint16_t expected)
{
    const mcm_make_offer_request value = {item, 8000};
    CHECK(mcm_encode_make_offer_request(&value, request, sizeof(request)) == MCM_CODEC_OK);
    call(MCM_MSG_MAKE_OFFER, buyer, MCM_MAKE_OFFER_REQUEST_SIZE, sizeof(response), expected);
}

static void operate(uint8_t type, uint32_t id, uint32_t user, size_t capacity, uint16_t expected)
{
    /* Both ID-only request types have the same four-byte layout. */
    const mcm_offer_id_request value = {id};
    CHECK(mcm_encode_offer_id_request(&value, request, sizeof(request)) == MCM_CODEC_OK);
    call(type, user, MCM_OFFER_ID_REQUEST_SIZE, capacity, expected);
}

static void invariants(void)
{
    size_t i, j;
    CHECK(store->item_count <= MCM_MAX_ITEMS && store->offer_count <= MCM_MAX_OFFERS &&
          store->trade_count <= MCM_MAX_TRADES);
    for (i = 0; i < store->trade_count; ++i) {
        const mcm_trade *t = &store->trades[i];
        const mcm_item *item = NULL;
        const mcm_offer *offer = NULL;
        for (j = 0; j < store->item_count; ++j)
            if (store->items[j].item_id == t->item_id) item = &store->items[j];
        for (j = 0; j < store->offer_count; ++j)
            if (store->offers[j].offer_id == t->offer_id) offer = &store->offers[j];
        CHECK(item != NULL && offer != NULL);
        CHECK(item->seller_id == t->seller_id && item->state == t->state);
        CHECK(offer->buyer_id == t->buyer_id && offer->price_cents == t->price_cents &&
              offer->trade_id == t->trade_id && offer->state == MCM_OFFER_ACCEPTED);
        CHECK(t->seller_id != t->buyer_id && t->seller_confirmed <= 1 && t->buyer_confirmed <= 1);
        CHECK((t->state == MCM_TRADE_COMPLETED) == (t->seller_confirmed && t->buyer_confirmed));
        for (j = i + 1; j < store->trade_count; ++j)
            CHECK(store->trades[j].item_id != t->item_id);
        for (j = 0; j < store->offer_count; ++j)
            CHECK(store->offers[j].item_id != t->item_id || store->offers[j].state != MCM_OFFER_PENDING);
    }
}

static void atomic_failures(void)
{
    const mcm_post_item_request p = {"book", "", 100};
    const mcm_make_offer_request o = {1, 90};
    reset();
    CHECK(mcm_encode_post_item_request(&p, request, sizeof(request)) == MCM_CODEC_OK);
    call(MCM_MSG_POST_ITEM, 1, MCM_POST_ITEM_REQUEST_SIZE, MCM_HEADER_SIZE + MCM_ITEM_WIRE_SIZE - 1,
         MCM_STATUS_INTERNAL_ERROR);
    post(0);
    CHECK(mcm_encode_make_offer_request(&o, request, sizeof(request)) == MCM_CODEC_OK);
    call(MCM_MSG_MAKE_OFFER, 2, MCM_MAKE_OFFER_REQUEST_SIZE, 0, MCM_STATUS_INTERNAL_ERROR);
    make_offer(1, 2, 0);
    make_offer(1, 3, 0);
    operate(MCM_MSG_REJECT_OFFER, 1, 1, 0, MCM_STATUS_INTERNAL_ERROR);
    operate(MCM_MSG_ACCEPT_OFFER, 1, 1, MCM_HEADER_SIZE + MCM_TRADE_WIRE_SIZE - 1,
            MCM_STATUS_INTERNAL_ERROR);
    CHECK(store->items[0].state == MCM_ITEM_AVAILABLE && store->offers[1].state == MCM_OFFER_PENDING);
    operate(MCM_MSG_ACCEPT_OFFER, 1, 1, sizeof(response), 0);
    CHECK(store->offers[1].state == MCM_OFFER_INVALIDATED);
    operate(MCM_MSG_CONFIRM_TRADE, 1, 1, 0, MCM_STATUS_INTERNAL_ERROR);
    operate(MCM_MSG_CONFIRM_TRADE, 1, 1, sizeof(response), 0);
    operate(MCM_MSG_CONFIRM_TRADE, 1, 2, 0, MCM_STATUS_INTERNAL_ERROR);
    CHECK(store->trades[0].seller_confirmed == 1 && store->trades[0].buyer_confirmed == 0);
    operate(MCM_MSG_CONFIRM_TRADE, 1, 2, sizeof(response), 0);
    invariants();
    /* Missing cross-record references are internal failures, not user misses. */
    store->offers[0].trade_id = 99;
    operate(MCM_MSG_ACCEPT_OFFER, 1, 1, sizeof(response), MCM_STATUS_INTERNAL_ERROR);
    store->offers[0].trade_id = 1;
    store->trades[0].offer_id = 99;
    operate(MCM_MSG_CONFIRM_TRADE, 1, 2, sizeof(response), MCM_STATUS_INTERNAL_ERROR);
    reset(); post(0); make_offer(1, 2, 0);
    store->offers[0].item_id = 99;
    operate(MCM_MSG_REJECT_OFFER, 1, 1, sizeof(response), MCM_STATUS_INTERNAL_ERROR);
    puts("PASS store: failed response preparation is atomic; broken associations return 9999");
}

static void capacity_and_ids(void)
{
    size_t i;
    reset();
    for (i = 0; i < MCM_MAX_ITEMS; ++i) post(0);
    post(MCM_STATUS_RESOURCE_LIMIT);
    CHECK(store->last_item_id == MCM_MAX_ITEMS);
    reset(); post(0);
    for (i = 0; i < MCM_MAX_OFFERS; ++i) {
        make_offer(1, 2, 0);
        operate(MCM_MSG_REJECT_OFFER, (uint32_t)i + 1, 1, sizeof(response), 0);
    }
    make_offer(1, 2, MCM_STATUS_RESOURCE_LIMIT);
    CHECK(store->last_offer_id == MCM_MAX_OFFERS);
    reset();
    for (i = 0; i < MCM_MAX_TRADES; ++i) {
        post(0); make_offer((uint32_t)i + 1, 2, 0);
        operate(MCM_MSG_ACCEPT_OFFER, (uint32_t)i + 1, 1, sizeof(response), 0);
        operate(MCM_MSG_CONFIRM_TRADE, (uint32_t)i + 1, 2, sizeof(response), 0);
        operate(MCM_MSG_CONFIRM_TRADE, (uint32_t)i + 1, 1, sizeof(response), 0);
    }
    CHECK(store->last_trade_id == MCM_MAX_TRADES);
    /* A retry at capacity must still return the existing completed trade. */
    operate(MCM_MSG_ACCEPT_OFFER, 1, 1, sizeof(response), 0);
    invariants();
    /* Equal item/trade capacities make a new pending item unreachable here;
     * inject only the occupied-count boundary into an otherwise valid setup. */
    reset(); post(0); make_offer(1, 2, 0); make_offer(1, 3, 0);
    store->trade_count = MCM_MAX_TRADES;
    operate(MCM_MSG_ACCEPT_OFFER, 1, 1, sizeof(response), MCM_STATUS_RESOURCE_LIMIT);

    reset(); store->last_item_id = UINT32_MAX - 1; post(0);
    CHECK(store->items[0].item_id == UINT32_MAX);
    post(MCM_STATUS_RESOURCE_LIMIT);
    store->last_offer_id = UINT32_MAX - 1;
    make_offer(UINT32_MAX, 2, 0);
    make_offer(UINT32_MAX, 2, MCM_STATUS_CONFLICT);
    make_offer(UINT32_MAX, 3, MCM_STATUS_RESOURCE_LIMIT);
    store->last_trade_id = UINT32_MAX - 1;
    operate(MCM_MSG_ACCEPT_OFFER, UINT32_MAX, 1, sizeof(response), 0);
    CHECK(store->trades[0].trade_id == UINT32_MAX);
    operate(MCM_MSG_CONFIRM_TRADE, UINT32_MAX, 2, sizeof(response), 0);
    operate(MCM_MSG_CONFIRM_TRADE, UINT32_MAX, 1, sizeof(response), 0);
    invariants();
    reset(); post(0); make_offer(1, 2, 0);
    store->last_trade_id = UINT32_MAX;
    operate(MCM_MSG_ACCEPT_OFFER, 1, 1, sizeof(response), MCM_STATUS_RESOURCE_LIMIT);
    reset(); store->last_event_id = UINT32_MAX;
    post(MCM_STATUS_RESOURCE_LIMIT);
    reset(); post(0); make_offer(1, 2, 0);
    store->last_event_id = UINT32_MAX;
    operate(MCM_MSG_ACCEPT_OFFER, 1, 1, sizeof(response), MCM_STATUS_RESOURCE_LIMIT);
    store->last_event_id = 1;
    operate(MCM_MSG_ACCEPT_OFFER, 1, 1, sizeof(response), 0);
    store->last_event_id = UINT32_MAX;
    operate(MCM_MSG_CONFIRM_TRADE, 1, 1, sizeof(response), 0);
    operate(MCM_MSG_CONFIRM_TRADE, 1, 2, sizeof(response), MCM_STATUS_RESOURCE_LIMIT);
    operate(MCM_MSG_ACCEPT_OFFER, 1, 1, sizeof(response), 0);
    CHECK(store->last_event_id == UINT32_MAX);
    puts("PASS store: actual 1024/8192/1024 capacities, terminal records retained, UINT32_MAX without wrap");
}

int main(void)
{
    store = calloc(1, sizeof(*store));
    before = malloc(sizeof(*before));
    CHECK(store != NULL && before != NULL);
    atomic_failures();
    capacity_and_ids();
    free(before); free(store);
    printf("PASS market store: %zu assertions\n", checks);
    return 0;
}
