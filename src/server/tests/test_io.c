/* Deterministic syscall faults; only connection-fault.o has renamed calls. */
#include "connection.h"
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>

static unsigned int sends, recvs;
static size_t output_size, input_offset;
static uint8_t output[SERVER_TX_CAPACITY];
static uint8_t input[MCM_MAX_FRAME_SIZE];
static size_t input_size = MCM_HEADER_SIZE;
static int send_error;
static int recv_eof;
static market_store market;

ssize_t test_send(int fd, const void *bytes, size_t size, int flags)
{
    (void)fd;
    (void)flags;
    ++sends;
    if (send_error != 0) {
        errno = send_error;
        return -1;
    }
    if (sends == 1 || sends == 3 || sends == 4) {
        errno = sends == 1 ? EINTR : (sends == 3 ? EAGAIN : EWOULDBLOCK);
        return -1;
    }
    if (size > 3)
        size = 3;
    memcpy(output + output_size, bytes, size);
    output_size += size;
    return (ssize_t)size;
}

ssize_t test_recv(int fd, void *bytes, size_t size, int flags)
{
    (void)fd;
    (void)flags;
    if (recv_eof)
        return 0;
    ++recvs;
    if (recvs == 1 || recvs == 3 || recvs == 4) {
        errno = recvs == 1 ? EINTR : (recvs == 3 ? EAGAIN : EWOULDBLOCK);
        return -1;
    }
    if (input_offset == input_size) {
        errno = EAGAIN;
        return -1;
    }
    if (size > 2)
        size = 2;
    if (size > input_size - input_offset)
        size = input_size - input_offset;
    memcpy(bytes, input + input_offset, size);
    input_offset += size;
    return (ssize_t)size;
}

int main(void)
{
    connection *conn = connection_create(-1);
    session_store store;
    mcm_header header = {MCM_PROTOCOL_MAGIC, MCM_PROTOCOL_VERSION,
                        MCM_MSG_LOGIN, MCM_FLAGS_REQUEST, 1, 4097};
    size_t i;
    assert(conn != NULL);
    session_store_init(&store);
    /* Queue wraps while short writes and retryable faults preserve every byte. */
    conn->tx_head = SERVER_TX_CAPACITY - 5;
    conn->tx_used = 1000;
    for (i = 0; i < conn->tx_used; ++i)
        conn->tx[(conn->tx_head + i) % SERVER_TX_CAPACITY] = (uint8_t)i;
    assert(connection_write(conn) == 0 && conn->tx_used == 997);
    assert(connection_write(conn) == 0 && conn->tx_used == 997);
    while (conn->tx_used != 0)
        assert(connection_write(conn) == 0);
    assert(output_size == 1000);
    for (i = 0; i < output_size; ++i)
        assert(output[i] == (uint8_t)i);
    conn->tx_used = SERVER_TX_CAPACITY - SERVER_RESPONSE_SIZE + 1;
    assert(!connection_can_read(conn));
    --conn->tx_used;
    assert(connection_can_read(conn));
    conn->tx_used = 0;
    /* Emit a safe header, then change only the declared length to 4097. */
    header.payload_length = 4096;
    assert(mcm_encode_header(&header, input, sizeof(input)) == MCM_CODEC_OK);
    input[MCM_OFFSET_PAYLOAD_LENGTH + 3] = 1;
    while (!conn->draining)
        assert(connection_read(conn, &store, &market, 100) == 0);
    assert(conn->rx_used == MCM_HEADER_SIZE && recvs >= 11);
    assert(!connection_can_read(conn));
    assert(!connection_finished(conn, 2099));
    assert(connection_finished(conn, 2100));
    send_error = EPIPE;
    assert(connection_write(conn) == -1);
    connection_destroy(conn, &store);

    /* A half-close releases identity immediately, including while send blocks. */
    conn = connection_create(-1);
    assert(conn != NULL);
    {
        const mcm_login_request request = {"demo_seller", "demo123"};
        assert(session_login(&store, &conn->session, &request) == 0);
    }
    conn->tx[0] = 42;
    conn->tx_used = 1;
    recv_eof = 1;
    assert(connection_read(conn, &store, &market, 3000) == 0);
    assert(store.online[0] == 0 && conn->session.session_id == 0);
    assert(conn->draining && !connection_can_read(conn));
    send_error = EAGAIN;
    assert(connection_write(conn) == 0 && conn->tx_used == 1);
    assert(!connection_finished(conn, 4999));
    assert(connection_finished(conn, 5000));
    connection_destroy(conn, &store);

    /* A queued business response must fit before reading/executing its request.
     * Exercise short recv + retryable faults, wrapped reply/cache, then EPIPE
     * after commit: disconnect loses the reply but never rolls back the item. */
    conn = connection_create(-1);
    assert(conn != NULL);
    {
        const mcm_login_request login = {"demo_seller", "demo123"};
        const mcm_post_item_request post = {"book", "", 99};
        assert(session_login(&store, &conn->session, &login) == 0);
        header.message_type = MCM_MSG_POST_ITEM;
        header.payload_length = MCM_POST_ITEM_REQUEST_SIZE;
        assert(mcm_encode_header(&header, input, sizeof(input)) == MCM_CODEC_OK);
        assert(mcm_encode_post_item_request(&post, input + MCM_HEADER_SIZE,
                                            sizeof(input) - MCM_HEADER_SIZE) == MCM_CODEC_OK);
    }
    input_size = MCM_HEADER_SIZE + MCM_POST_ITEM_REQUEST_SIZE;
    input_offset = 0;
    recvs = 0;
    recv_eof = 0;
    conn->tx_used = SERVER_TX_CAPACITY - SERVER_RESPONSE_SIZE + 1;
    assert(connection_read(conn, &store, &market, 6000) == 0);
    assert(recvs == 0 && input_offset == 0 && market.item_count == 0);
    conn->tx_used = 0;
    conn->tx_head = SERVER_TX_CAPACITY - 10;
    while (input_offset != input_size)
        assert(connection_read(conn, &store, &market, 6000) == 0);
    assert(market.item_count == 1 && market.last_item_id == 1);
    assert(conn->tx_used == MCM_HEADER_SIZE + MCM_ITEM_WIRE_SIZE);
    assert(conn->cache[0].response_size == conn->tx_used);
    for (i = 0; i < conn->tx_used; ++i)
        assert(conn->tx[(conn->tx_head + i) % SERVER_TX_CAPACITY] == conn->cache[0].response[i]);
    input_offset = 0;
    while (input_offset != input_size)
        assert(connection_read(conn, &store, &market, 6000) == 0);
    assert(market.item_count == 1 && conn->tx_used == 2 * conn->cache[0].response_size);
    send_error = EPIPE;
    assert(connection_write(conn) == -1);
    connection_destroy(conn, &store);
    assert(market.item_count == 1 && store.online[0] == 0);
    puts("PASS IO: short writes, ring wrap, send/recv EINTR/EAGAIN/EWOULDBLOCK, backpressure, 2000ms drain, EPIPE, half-close cleanup");
    puts("PASS business IO: no execution under backpressure, wrapped response/cache replay, committed state survives EPIPE");
    return 0;
}
