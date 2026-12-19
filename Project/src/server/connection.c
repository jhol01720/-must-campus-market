#include "campus_db.h"
#include "connection.h"
#include "enhanced.h"
#include "market_runtime.h"

#include <errno.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>

connection *connection_create(int fd)
{
    connection *conn = calloc(1, sizeof(*conn));
    if (conn != NULL) {
        conn->fd = fd;
        conn->rx_target = MCM_HEADER_SIZE;
    }
    return conn;
}

void connection_destroy(connection *conn, session_store *store)
{
    /* No retries of close: an interrupted close may already have freed fd. */
    session_release(store, &conn->session);
    (void)close(conn->fd);
    /* Cached credentials live only in this allocation, never in logs. */
    free(conn);
}

bool connection_can_read(const connection *conn)
{
    return !conn->draining &&
           SERVER_TX_CAPACITY - conn->tx_used >= SERVER_RESPONSE_SIZE;
}

static void enqueue(connection *conn, const uint8_t *bytes, size_t size)
{
    size_t tail = (conn->tx_head + conn->tx_used) % SERVER_TX_CAPACITY;
    size_t first = SERVER_TX_CAPACITY - tail;
    if (first > size)
        first = size;
    memcpy(conn->tx + tail, bytes, first);
    memcpy(conn->tx, bytes + first, size - first);
    conn->tx_used += size;
}

static const char *error_text(uint16_t status, uint8_t type)
{
    switch (status) {
    case MCM_STATUS_INVALID_MESSAGE:
        return type == MCM_MSG_LOGIN ? "invalid login payload" : "invalid message";
    case MCM_STATUS_UNAUTHORIZED: return "login required";
    case MCM_STATUS_INVALID_CREDENTIALS: return "invalid credentials";
    case MCM_STATUS_DUPLICATE_LOGIN: return "duplicate login";
    case MCM_STATUS_ALREADY_AUTHENTICATED: return "already authenticated";
    case MCM_STATUS_REQUEST_ID_CONFLICT: return "request id conflict";
    case MCM_STATUS_STALE_REQUEST_ID: return "stale request id";
    case MCM_STATUS_NOT_FOUND: return "not found";
    case MCM_STATUS_INVALID_STATE: return "invalid state";
    case MCM_STATUS_ITEM_NOT_AVAILABLE: return "item not available";
    case MCM_STATUS_FORBIDDEN: return "forbidden";
    case MCM_STATUS_CONFLICT: return "pending offer exists";
    case MCM_STATUS_CONTACT_BLOCKED: return "contact blocked";
    case MCM_STATUS_CONTACT_COOLDOWN: return "contact cooldown";
    case MCM_STATUS_REWRITE: return "rewrite message";
    case MCM_STATUS_INCIDENT_LIMIT: return "report window limit";
    case MCM_STATUS_RESOURCE_LIMIT: return "resource limit";
    case MCM_STATUS_PAYLOAD_TOO_LARGE: return "payload too large";
    case MCM_STATUS_UNSUPPORTED_VERSION: return "unsupported version";
    default: return "internal error";
    }
}

static int make_response(const connection *conn, uint16_t status,
                         uint8_t *out, size_t *size, const char *override)
{
    mcm_header header = {MCM_PROTOCOL_MAGIC, MCM_PROTOCOL_VERSION,
                        MCM_MSG_LOGIN, MCM_FLAGS_SUCCESS,
                        conn->header.request_id, MCM_LOGIN_SUCCESS_SIZE};
    size_t payload_size = MCM_LOGIN_SUCCESS_SIZE;
    if (status == 0) {
        mcm_login_success value = {conn->session.session_id, conn->session.user_id};
        if (mcm_encode_login_success(&value, out + MCM_HEADER_SIZE,
                                     SERVER_RESPONSE_SIZE - MCM_HEADER_SIZE) != MCM_CODEC_OK)
            return -1;
    } else {
        mcm_error_response error = {0};
        const char *message = override ? override : error_text(status, conn->header.message_type);
        error.status_code = status;
        error.original_type = conn->header.message_type;
        error.message_length = (uint8_t)strlen(message);
        memcpy(error.message, message, (size_t)error.message_length + 1);
        if (mcm_encode_error_response(&error, out + MCM_HEADER_SIZE,
                                      SERVER_RESPONSE_SIZE - MCM_HEADER_SIZE,
                                      &payload_size) != MCM_CODEC_OK)
            return -1;
        header.message_type = MCM_MSG_ERROR_RESPONSE;
        header.flags = MCM_FLAGS_FAILURE;
        header.payload_length = (uint32_t)payload_size;
    }
    if (mcm_encode_header(&header, out, SERVER_RESPONSE_SIZE) != MCM_CODEC_OK)
        return -1;
    *size = MCM_HEADER_SIZE + payload_size;
    return 0;
}

static int reply_error(connection *conn, uint16_t status, bool drain, uint64_t now_ms)
{
    uint8_t response[SERVER_RESPONSE_SIZE];
    size_t size;
    if (make_response(conn, status, response, &size, NULL) < 0)
        return -1;
    enqueue(conn, response, size);
    if (drain) {
        conn->draining = true;
        conn->drain_deadline_ms = now_ms + MCM_ERROR_DRAIN_TIMEOUT_MS;
    }
    return 0;
}

static int dispatch(connection *conn, session_store *store,
                    market_store *market, uint64_t now_ms)
{
    size_t i, response_size;
    uint16_t status = 0;
    uint8_t response[SERVER_RESPONSE_SIZE];
    mcm_login_request login;
    request_entry *entry;
    int save_failed=0;
    mcm_udp_event event={0};
    for (i = 0; i < MCM_REQUEST_CACHE_SIZE; ++i) {
        entry = &conn->cache[i];
        if (entry->request_id == conn->header.request_id) {
            if (entry->request_size != conn->rx_used ||
                memcmp(entry->request, conn->rx, conn->rx_used) != 0)
                return reply_error(conn, MCM_STATUS_REQUEST_ID_CONFLICT, true, now_ms);
            enqueue(conn, entry->response, entry->response_size);
            return 0; /* Replay never changes FIFO eviction order. */
        }
    }
    if (conn->header.request_id <= conn->highest_id)
        return reply_error(conn, MCM_STATUS_STALE_REQUEST_ID, false, now_ms);
    if (conn->header.flags != MCM_FLAGS_REQUEST)
        status = MCM_STATUS_INVALID_MESSAGE;
    else if (conn->header.message_type == MCM_MSG_LOGIN) {
        if (mcm_decode_login_request(conn->rx + MCM_HEADER_SIZE,
                                    conn->header.payload_length, &login) != MCM_CODEC_OK)
            status = MCM_STATUS_INVALID_MESSAGE;
        else if (market && market->runtime && market->runtime->db)
            status=campus_login(market,store,&conn->session,&login);
        else {
            status = session_login(store, &conn->session, &login);
            if (status==MCM_STATUS_INVALID_CREDENTIALS) {
                uint32_t id;
                status=account_verify(market,&login,&id);
                if (!status) status=session_claim(store,&conn->session,id);
            }
        }
    }
    else
        status = market_execute(market, conn->session.user_id, &conn->header,
                                  conn->rx + MCM_HEADER_SIZE, response,
                                  sizeof(response), &response_size, &save_failed, &event);
    const char *error_detail=save_failed ? "snapshot save failed" : NULL;
    if (status && conn->header.flags==MCM_FLAGS_REQUEST && conn->header.message_type==MCM_MSG_MOVE_PUBLISH &&
        market && market->runtime && market->runtime->db && market->runtime->move_row_error[0])
        error_detail=market->runtime->move_row_error;
    if ((status != 0 || conn->header.message_type == MCM_MSG_LOGIN) &&
        make_response(conn, status, response, &response_size, error_detail) < 0)
        return -1; /* Caller releases any newly bound session. */
    enqueue(conn, response, response_size);
    entry = &conn->cache[conn->next_entry];
    entry->request_id = conn->header.request_id;
    entry->request_size = conn->rx_used;
    entry->response_size = response_size;
    memcpy(entry->request, conn->rx, conn->rx_used);
    memcpy(entry->response, response, response_size);
    market_notify(market, &event);
    conn->highest_id = conn->header.request_id;
    conn->next_entry = (conn->next_entry + 1) % MCM_REQUEST_CACHE_SIZE;
    return 0;
}

int connection_read(connection *conn, session_store *store,
                    market_store *market, uint64_t now_ms)
{
    unsigned int calls;
    for (calls = 0; calls < SERVER_IO_BUDGET && connection_can_read(conn); ++calls) {
        ssize_t count = recv(conn->fd, conn->rx + conn->rx_used,
                             conn->rx_target - conn->rx_used, 0);
        if (count == 0) {
            /* A write-half-close still permits receiving our queued replies.
             * Only drain at a frame boundary; truncated input is discarded.
             * Release identity now, even if the peer stops reading replies.
             */
            if (conn->rx_used == 0 && conn->tx_used != 0) {
                session_release(store, &conn->session);
                conn->draining = true;
                conn->drain_deadline_ms = now_ms + MCM_ERROR_DRAIN_TIMEOUT_MS;
                return 0;
            }
            return -1;
        }
        if (count < 0) {
            if (errno == EINTR)
                continue;
            return (errno == EAGAIN || errno == EWOULDBLOCK) ? 0 : -1;
        }
        conn->rx_used += (size_t)count;
        if (conn->rx_used < conn->rx_target)
            continue;
        if (conn->rx_target == MCM_HEADER_SIZE) {
            mcm_codec_result validation;
            if (mcm_decode_header(conn->rx, conn->rx_used, &conn->header) != MCM_CODEC_OK)
                return -1;
            validation = mcm_validate_header(&conn->header);
            /* Preserve protocol error priority; invalid flags are recoverable. */
            if (conn->header.magic != MCM_PROTOCOL_MAGIC || conn->header.request_id == 0)
                return -1;
            if (conn->header.version != MCM_PROTOCOL_VERSION)
                return reply_error(conn, MCM_STATUS_UNSUPPORTED_VERSION, true, now_ms);
            if (conn->header.payload_length > MCM_MAX_PAYLOAD_SIZE)
                return reply_error(conn, MCM_STATUS_PAYLOAD_TOO_LARGE, true, now_ms);
            if (validation != MCM_CODEC_OK && conn->header.flags == MCM_FLAGS_REQUEST)
                return -1; /* Unexpected codec contract failure. */
            conn->rx_target = MCM_HEADER_SIZE + conn->header.payload_length;
            if (conn->rx_used < conn->rx_target)
                continue;
        }
        if (dispatch(conn, store, market, now_ms) < 0)
            return -1;
        conn->rx_used = 0;
        conn->rx_target = MCM_HEADER_SIZE;
    }
    return 0;
}

int connection_write(connection *conn)
{
    unsigned int calls;
    for (calls = 0; calls < SERVER_IO_BUDGET && conn->tx_used != 0; ++calls) {
        size_t size = SERVER_TX_CAPACITY - conn->tx_head;
        ssize_t count;
        if (size > conn->tx_used)
            size = conn->tx_used;
        count = send(conn->fd, conn->tx + conn->tx_head, size, 0);
        if (count < 0) {
            if (errno == EINTR)
                continue;
            return (errno == EAGAIN || errno == EWOULDBLOCK) ? 0 : -1;
        }
        if (count == 0)
            return -1;
        conn->tx_head = (conn->tx_head + (size_t)count) % SERVER_TX_CAPACITY;
        conn->tx_used -= (size_t)count;
    }
    return 0;
}

bool connection_finished(const connection *conn, uint64_t now_ms)
{
    return conn->draining &&
           (conn->tx_used == 0 || now_ms >= conn->drain_deadline_ms);
}
