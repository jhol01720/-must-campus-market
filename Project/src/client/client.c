#include "market.h"
#include "net_io.h"
#include "client_market.h"
#include <errno.h>
#include <inttypes.h>
#include <limits.h>
#include <poll.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <termios.h>
#include <unistd.h>

static volatile sig_atomic_t interrupted;
static void on_signal(int signal_number) { (void)signal_number; interrupted = 1; }

enum { LINE_END = 0, LINE_OK = 1, LINE_LONG = 2, LINE_ERROR = -1,
       LINE_DISCONNECTED = -2, LINE_UNEXPECTED = -3 };

/* Unbuffered stdin permits polling both the terminal and the connection.
 * Oversized/NUL-containing lines are drained, never silently truncated. */
static int read_line(int fd, char *out, size_t capacity, int secret) {
    struct termios saved;
    int hidden = 0, result = LINE_ERROR, invalid = 0, pending_cr = 0;
    size_t used = 0;
    if (secret && isatty(STDIN_FILENO)) {
        if (tcgetattr(STDIN_FILENO, &saved) < 0) return LINE_ERROR;
        struct termios quiet = saved;
        quiet.c_lflag &= (tcflag_t)~ECHO;
        if (tcsetattr(STDIN_FILENO, TCSANOW, &quiet) < 0) return LINE_ERROR;
        hidden = 1;
    }
    while (!interrupted) {
        struct pollfd descriptors[2] = {{STDIN_FILENO, POLLIN, 0}, {fd, POLLIN, 0}};
        int ready = poll(descriptors, 2, -1);
        if (ready < 0) { if (errno == EINTR) continue; break; }
        if (descriptors[1].revents) {
            uint8_t byte;
            ssize_t n = recv(fd, &byte, 1, MSG_PEEK);
            if (n == 0) { result = LINE_DISCONNECTED; break; }
            if (n > 0) { result = LINE_UNEXPECTED; break; }
            if (errno != EAGAIN && errno != EWOULDBLOCK && errno != EINTR) break;
        }
        if (descriptors[0].revents & POLLNVAL) break;
        if (!(descriptors[0].revents & (POLLIN | POLLHUP | POLLERR))) continue;
        int c = getchar();
        if (c == EOF) {
            if (ferror(stdin)) break;
            /* Unterminated input at EOF does not execute a partial command. */
            result = LINE_END; break;
        }
        if (c == '\n') {
            out[used] = '\0';
            result = invalid ? LINE_LONG : LINE_OK;
            break;
        }
        /* Accept CRLF even at the field length limit; an embedded CR is
         * preserved so the codec rejects it rather than silently stripping it. */
        if (pending_cr) {
            if (used + 1 >= capacity) invalid = 1;
            else out[used++] = '\r';
            pending_cr = 0;
        }
        if (c == '\r') { pending_cr = 1; continue; }
        if (c == 0 || used + 1 >= capacity) invalid = 1;
        else out[used++] = (char)c;
    }
    if (hidden) {
        if (tcsetattr(STDIN_FILENO, TCSANOW, &saved) < 0) result = LINE_ERROR;
        putchar('\n');
    }
    return result;
}

static int input_failure(int result) {
    if (result == LINE_END || interrupted) return 0;
    if (result == LINE_DISCONNECTED) fprintf(stderr, "ERROR disconnected\n");
    else if (result == LINE_UNEXPECTED) fprintf(stderr, "ERROR unexpected response\n");
    else fprintf(stderr, "ERROR input failure\n");
    return 1;
}

static int number(const char *text, unsigned limit, unsigned *out) {
    unsigned value = 0;
    if (*text == '\0') return 0;
    for (; *text; text++) {
        if (*text < '0' || *text > '9') return 0;
        unsigned digit = (unsigned)(*text - '0');
        if (value > (limit - digit) / 10) return 0;
        value = value * 10 + digit;
    }
    if (value == 0 || value > limit) return 0;
    *out = value;
    return 1;
}

/* Strict decimal parser: no sign, whitespace, comma, exponent or leading '+'.
 * zero_ok=1 permits 0 (cursors, wildcard filters and optional item_id). */
static int parse_u32(const char *text, uint32_t max, int zero_ok, uint32_t *out) {
    uint64_t value = 0;
    if (text == NULL || *text == '\0') return 0;
    for (const char *p = text; *p; p++) {
        if (*p < '0' || *p > '9') return 0;
        value = value * 10u + (uint64_t)(*p - '0');
        if (value > max) return 0;
    }
    if (!zero_ok && value == 0) return 0;
    *out = (uint32_t)value;
    return 1;
}

/* Money is parsed as integer cents: 200 / 200.5 / 200.50 -> 20000 / 20050.
 * At least one integer digit; a decimal point needs 1..2 digits. Reject
 * signs, zero, more than two decimals and anything above 9999999 cents. */
static int parse_price(const char *text, uint32_t *out) {
    uint64_t whole = 0;
    uint32_t frac = 0;
    int whole_digits = 0, frac_digits = 0;
    const char *p = text;
    if (p == NULL || *p == '\0') return 0;
    while (*p >= '0' && *p <= '9') {
        whole = whole * 10u + (uint64_t)(*p - '0');
        if (whole > 9999999u) return 0;
        whole_digits++;
        p++;
    }
    if (whole_digits == 0) return 0;
    if (*p == '.') {
        p++;
        while (*p >= '0' && *p <= '9') {
            if (frac_digits >= 2) return 0;
            frac = frac * 10u + (uint32_t)(*p - '0');
            frac_digits++;
            p++;
        }
        if (frac_digits == 0) return 0;
    }
    if (*p != '\0') return 0;
    while (frac_digits < 2) { frac *= 10u; frac_digits++; }
    uint64_t cents = whole * 100u + frac;
    if (cents < MCM_PRICE_MIN_CENTS || cents > MCM_PRICE_MAX_CENTS) return 0;
    *out = (uint32_t)cents;
    return 1;
}

static int split_fields(char *line, char **fields, int max) {
    int n = 0;
    char *save = NULL;
    for (char *tok = strtok_r(line, " \t", &save); tok;
         tok = strtok_r(NULL, " \t", &save)) {
        if (n == max) return -1;
        fields[n++] = tok;
    }
    return n;
}

static const char *item_state_name(uint8_t state) {
    switch (state) {
    case MCM_ITEM_AVAILABLE: return "AVAILABLE";
    case MCM_ITEM_RESERVED: return "RESERVED";
    case MCM_ITEM_OFF_SHELF: return "OFF_SHELF";
    case MCM_ITEM_COMPLETED: return "COMPLETED";
    default: return "UNKNOWN";
    }
}
static const char *offer_state_name(uint8_t state) {
    switch (state) {
    case MCM_OFFER_PENDING: return "PENDING";
    case MCM_OFFER_ACCEPTED: return "ACCEPTED";
    case MCM_OFFER_INQUIRY: return "INQUIRY";
    case MCM_OFFER_REJECTED: return "REJECTED";
    case MCM_OFFER_INVALIDATED: return "INVALIDATED";
    default: return "UNKNOWN";
    }
}
static const char *trade_state_name(uint8_t state) {
    switch (state) {
    case MCM_TRADE_RESERVED: return "RESERVED";
    case MCM_TRADE_CANCELLED: return "CANCELLED";
    case MCM_TRADE_COMPLETED: return "COMPLETED";
    default: return "UNKNOWN";
    }
}

/* Integer division only: never round a price through floating point. */
static void print_item(const mcm_item *v) {
    printf("item_id=%" PRIu32 " seller_id=%" PRIu32 " title=%s description=%s "
           "price=%" PRIu32 ".%02" PRIu32 " state=%s\n",
           v->item_id, v->seller_id, v->title, v->description,
           v->price_cents / 100u, v->price_cents % 100u, item_state_name(v->state));
}
static void print_offer(const mcm_offer *v) {
    printf("offer_id=%" PRIu32 " item_id=%" PRIu32 " buyer_id=%" PRIu32 " "
           "price=%" PRIu32 ".%02" PRIu32 " state=%s trade_id=%" PRIu32 "\n",
           v->offer_id, v->item_id, v->buyer_id,
           v->price_cents / 100u, v->price_cents % 100u,
           offer_state_name(v->state), v->trade_id);
}
static void print_trade(const mcm_trade *v) {
    printf("trade_id=%" PRIu32 " item_id=%" PRIu32 " offer_id=%" PRIu32 " "
           "seller_id=%" PRIu32 " buyer_id=%" PRIu32 " "
           "price=%" PRIu32 ".%02" PRIu32 " state=%s "
           "seller_confirmed=%u buyer_confirmed=%u\n",
           v->trade_id, v->item_id, v->offer_id, v->seller_id, v->buyer_id,
           v->price_cents / 100u, v->price_cents % 100u,
           trade_state_name(v->state),
           (unsigned)v->seller_confirmed, (unsigned)v->buyer_confirmed);
}

static void help(void) {
    puts("Commands: login, status, help, quit, post, items, offer, offers, accept, reject, trades, confirm");
    puts("Student email registration/login: python3 scripts/student_cli.py register | login | bind");
    puts("login prompts for student_id and password; password is hidden on a terminal");
    puts("post: prompts title (required), description (may be empty), price like 200 / 200.5 / 200.50");
    puts("items [after_id] [limit] [state_filter]   state: 0 all, 1 AVAILABLE, 2 RESERVED, 3 COMPLETED");
    puts("offer <item_id> <price>");
    puts("offers <received|sent> [item_id] [after_id] [limit] [state_filter]   state: 0..4");
    puts("accept <offer_id>   reject <offer_id>   confirm <trade_id>");
    puts("agree <offer_id> [price]   specify the current price for a revised offer");
    puts("trades [all|seller|buyer] [item_id] [after_id] [limit] [state_filter]   state: 0/2/3");
    puts("Use the printed next_after_id for the next page; 0 means the last page.");
}

/* One request deadline covers sending and receiving, including all fragments. */
static mcm_io_result login_exchange(int fd, mcm_frame_reader *reader,
    const mcm_login_request *request, uint32_t id, int timeout_ms,
    mcm_frame *response) {
    uint8_t wire[MCM_HEADER_SIZE + MCM_LOGIN_REQUEST_SIZE];
    mcm_header header = {MCM_PROTOCOL_MAGIC, MCM_PROTOCOL_VERSION, MCM_MSG_LOGIN,
                        MCM_FLAGS_REQUEST, id, MCM_LOGIN_REQUEST_SIZE};
    if (mcm_encode_header(&header, wire, MCM_HEADER_SIZE) != MCM_CODEC_OK ||
        mcm_encode_login_request(request, wire + MCM_HEADER_SIZE,
                                 MCM_LOGIN_REQUEST_SIZE) != MCM_CODEC_OK)
        return MCM_IO_ARGUMENT;
    int64_t now = mcm_now_ms();
    if (now < 0) return MCM_IO_SYSTEM;
    size_t sent;
    mcm_io_result result = mcm_send_all(fd, wire, sizeof wire, now + timeout_ms, &sent);
    memset(wire, 0, sizeof wire);
    if (result != MCM_IO_OK) return result;
    return mcm_recv_frame(fd, reader, now + timeout_ms, response);
}

typedef struct {
    int fd;
    mcm_market_client *market;
} cli_ctx;

/* Print the result of a B API call. Return 1 when the loop must stop.
 * Business errors keep the session; IO/protocol failures are fatal and
 * remind the user that a write may already have committed. */
static int handle_result(mcm_client_result rc, const mcm_market_client *market) {
    if (rc == MCM_CLIENT_OK) return 0;
    if (rc == MCM_CLIENT_REMOTE_ERROR) {
        printf("BUSINESS_ERROR code=%u message=%s\n",
               (unsigned)market->error.status_code, market->error.message);
        if (!market->usable) {
            fprintf(stderr, "ERROR connection unusable after business error; reconnect and query\n");
            return 1;
        }
        return 0;
    }
    if (rc == MCM_CLIENT_INVALID_INPUT) {
        puts("INPUT_ERROR invalid input; no request was sent");
        return 0;
    }
    if (rc == MCM_CLIENT_IO_ERROR) {
        fprintf(stderr, "ERROR %s (%s); the write may have committed, "
                        "restart the client, log in and query the result\n",
                mcm_io_message(market->io_result), mcm_client_message(rc));
        return 1;
    }
    fprintf(stderr, "ERROR %s; the write may have committed, "
                    "restart the client, log in and query the result\n",
            mcm_client_message(rc));
    return 1;
}

/* All command handlers return 0 to continue, 1 to leave the loop. */
#define FATAL(code) do { *(exit_code) = (code); return 1; } while (0)

static int cmd_post(cli_ctx *ctx, char **f, int n, int *exit_code) {
    (void)f;
    if (n != 1) { puts("INPUT_ERROR usage: post"); return 0; }
    mcm_post_item_request request = {{0}, {0}, 0};
    char price_text[64] = {0};
    int bad = 0;
    printf("title: ");
    int line = read_line(ctx->fd, request.title, sizeof request.title, 0);
    if (line == LINE_LONG) bad = 1;
    else if (line != LINE_OK) { memset(&request, 0, sizeof request); FATAL(input_failure(line)); }
    printf("description: ");
    line = read_line(ctx->fd, request.description, sizeof request.description, 0);
    if (line == LINE_LONG) bad = 1;
    else if (line != LINE_OK) { memset(&request, 0, sizeof request); FATAL(input_failure(line)); }
    printf("price: ");
    line = read_line(ctx->fd, price_text, sizeof price_text, 0);
    if (line == LINE_LONG) bad = 1;
    else if (line != LINE_OK) { memset(&request, 0, sizeof request); FATAL(input_failure(line)); }
    if (bad) {
        memset(&request, 0, sizeof request);
        puts("INPUT_ERROR title/description/price too long or contains NUL");
        return 0;
    }
    if (request.title[0] == '\0') {
        memset(&request, 0, sizeof request);
        puts("INPUT_ERROR title is required");
        return 0;
    }
    if (!parse_price(price_text, &request.price_cents)) {
        memset(&request, 0, sizeof request);
        puts("INPUT_ERROR invalid price; use 0.01..99999.99 with at most two decimals");
        return 0;
    }
    mcm_item item;
    mcm_client_result rc = mcm_client_post_item(ctx->market, &request, &item);
    memset(&request, 0, sizeof request);
    if (handle_result(rc, ctx->market)) FATAL(1);
    if (rc == MCM_CLIENT_OK) {
        printf("POST_OK item_id=%" PRIu32 "\n", item.item_id);
        print_item(&item);
    }
    return 0;
}

static int cmd_items(cli_ctx *ctx, char **f, int n, int *exit_code) {
    if (n < 1 || n > 4) {
        puts("INPUT_ERROR usage: items [after_id] [limit] [state_filter]");
        return 0;
    }
    mcm_list_items_request query = {0, 10, 0};
    uint32_t value;
    if (n >= 2 && !parse_u32(f[1], UINT32_MAX, 1, &query.after_id)) {
        puts("INPUT_ERROR invalid after_id"); return 0;
    }
    if (n >= 3) {
        if (!parse_u32(f[2], MCM_PAGE_LIMIT, 0, &value)) {
            puts("INPUT_ERROR limit must be 1..10"); return 0;
        }
        query.limit = (uint16_t)value;
    }
    if (n >= 4) {
        if (!parse_u32(f[3], MCM_ITEM_COMPLETED, 1, &value)) {
            puts("INPUT_ERROR state_filter must be 0..3"); return 0;
        }
        query.state_filter = (uint8_t)value;
    }
    mcm_item_page page;
    mcm_client_result rc = mcm_client_list_items(ctx->market, &query, &page);
    if (handle_result(rc, ctx->market)) FATAL(1);
    if (rc == MCM_CLIENT_OK) {
        printf("ITEMS_OK count=%u next_after_id=%" PRIu32 "\n",
               (unsigned)page.count, page.next_after_id);
        if (page.count == 0) puts("(no items on this page)");
        for (unsigned i = 0; i < page.count; i++) print_item(&page.records[i]);
        if (page.next_after_id)
            printf("next page: items %" PRIu32 " %u %u\n", page.next_after_id,
                   (unsigned)query.limit, (unsigned)query.state_filter);
    }
    return 0;
}

static int cmd_offer(cli_ctx *ctx, char **f, int n, int *exit_code) {
    if (n != 3) { puts("INPUT_ERROR usage: offer <item_id> <price>"); return 0; }
    mcm_make_offer_request query = {0, 0};
    if (!parse_u32(f[1], UINT32_MAX, 0, &query.item_id)) {
        puts("INPUT_ERROR invalid item_id"); return 0;
    }
    if (!parse_price(f[2], &query.price_cents)) {
        puts("INPUT_ERROR invalid price; use 0.01..99999.99 with at most two decimals");
        return 0;
    }
    mcm_offer offer;
    mcm_client_result rc = mcm_client_make_offer(ctx->market, &query, &offer);
    if (handle_result(rc, ctx->market)) FATAL(1);
    if (rc == MCM_CLIENT_OK) {
        printf("OFFER_OK offer_id=%" PRIu32 "\n", offer.offer_id);
        print_offer(&offer);
    }
    return 0;
}

static int cmd_offers(cli_ctx *ctx, char **f, int n, int *exit_code) {
    if (n < 2 || n > 6) {
        puts("INPUT_ERROR usage: offers <received|sent> [item_id] [after_id] [limit] [state_filter]");
        return 0;
    }
    mcm_list_offers_request query = {0};
    query.limit = 10;
    if (strcmp(f[1], "received") == 0) query.scope = 0;
    else if (strcmp(f[1], "sent") == 0) query.scope = 1;
    else { puts("INPUT_ERROR offers direction must be received or sent"); return 0; }
    uint32_t value;
    if (n >= 3 && !parse_u32(f[2], UINT32_MAX, 1, &query.item_id)) {
        puts("INPUT_ERROR invalid item_id"); return 0;
    }
    if (n >= 4 && !parse_u32(f[3], UINT32_MAX, 1, &query.after_id)) {
        puts("INPUT_ERROR invalid after_id"); return 0;
    }
    if (n >= 5) {
        if (!parse_u32(f[4], MCM_PAGE_LIMIT, 0, &value)) {
            puts("INPUT_ERROR limit must be 1..10"); return 0;
        }
        query.limit = (uint16_t)value;
    }
    if (n >= 6) {
        if (!parse_u32(f[5], MCM_OFFER_INVALIDATED, 1, &value)) {
            puts("INPUT_ERROR state_filter must be 0..4"); return 0;
        }
        query.state_filter = (uint8_t)value;
    }
    mcm_offer_page page;
    mcm_client_result rc = mcm_client_list_offers(ctx->market, &query, &page);
    if (handle_result(rc, ctx->market)) FATAL(1);
    if (rc == MCM_CLIENT_OK) {
        printf("OFFERS_OK count=%u next_after_id=%" PRIu32 "\n",
               (unsigned)page.count, page.next_after_id);
        if (page.count == 0) puts("(no offers on this page)");
        for (unsigned i = 0; i < page.count; i++) print_offer(&page.records[i]);
        if (page.next_after_id)
            printf("next page: offers %s %" PRIu32 " %" PRIu32 " %u %u\n",
                   query.scope ? "sent" : "received", query.item_id,
                   page.next_after_id, (unsigned)query.limit,
                   (unsigned)query.state_filter);
    }
    return 0;
}

static int cmd_accept(cli_ctx *ctx, char **f, int n, int *exit_code) {
    if (n != 2) { puts("INPUT_ERROR usage: accept <offer_id>"); return 0; }
    mcm_offer_id_request query = {0};
    if (!parse_u32(f[1], UINT32_MAX, 0, &query.offer_id)) {
        puts("INPUT_ERROR invalid offer_id"); return 0;
    }
    mcm_trade trade;
    mcm_client_result rc = mcm_client_accept_offer(ctx->market, &query, &trade);
    if (handle_result(rc, ctx->market)) FATAL(1);
    if (rc == MCM_CLIENT_OK) {
        printf("ACCEPT_OK trade_id=%" PRIu32 "\n", trade.trade_id);
        print_trade(&trade);
    }
    return 0;
}

static int cmd_decide_offer(cli_ctx *ctx, char **f, int n, int *exit_code) {
    int agree = strcmp(f[0], "agree") == 0;
    if (n != 2 && !(agree && n == 3)) { printf("INPUT_ERROR usage: %s <offer_id>\n", f[0]); return 0; }
    mcm_offer_id_request query = {0};
    if (!parse_u32(f[1], UINT32_MAX, 0, &query.offer_id)) {
        puts("INPUT_ERROR invalid offer_id"); return 0;
    }
    mcm_offer offer;
    uint32_t price;
    mcm_client_result rc;
    if (agree && n==3) {
        if (!parse_price(f[2],&price)) { puts("INPUT_ERROR invalid price"); return 0; }
        rc=mcm_client_agree_at_price(ctx->market,&query,price,&offer);
        if (rc==MCM_CLIENT_INVALID_INPUT) { puts("INPUT_ERROR check the current offer price"); return 0; }
    } else if (agree) rc=mcm_client_agree_offer(ctx->market,&query,&offer);
    else rc=mcm_client_reject_offer(ctx->market,&query,&offer);
    if (handle_result(rc, ctx->market)) FATAL(1);
    if (rc == MCM_CLIENT_OK) {
        printf("%s offer_id=%" PRIu32 "\n", agree ? "AGREE_OK" : "REJECT_OK", offer.offer_id);
        print_offer(&offer);
    }
    return 0;
}

static int cmd_trades(cli_ctx *ctx, char **f, int n, int *exit_code) {
    if (n < 1 || n > 6) {
        puts("INPUT_ERROR usage: trades [all|seller|buyer] [item_id] [after_id] [limit] [state_filter]");
        return 0;
    }
    mcm_list_trades_request query = {0};
    query.limit = 10;
    int first = 1;
    if (n >= 2) {
        if (strcmp(f[1], "all") == 0) { query.role_filter = 0; first = 2; }
        else if (strcmp(f[1], "seller") == 0) { query.role_filter = 1; first = 2; }
        else if (strcmp(f[1], "buyer") == 0) { query.role_filter = 2; first = 2; }
    }
    int positional = n - first;
    if (positional > 4) { puts("INPUT_ERROR too many trades arguments"); return 0; }
    uint32_t value;
    if (positional >= 1 && !parse_u32(f[first], UINT32_MAX, 1, &query.item_id)) {
        puts("INPUT_ERROR invalid item_id"); return 0;
    }
    if (positional >= 2 && !parse_u32(f[first + 1], UINT32_MAX, 1, &query.after_id)) {
        puts("INPUT_ERROR invalid after_id"); return 0;
    }
    if (positional >= 3) {
        if (!parse_u32(f[first + 2], MCM_PAGE_LIMIT, 0, &value)) {
            puts("INPUT_ERROR limit must be 1..10"); return 0;
        }
        query.limit = (uint16_t)value;
    }
    if (positional >= 4) {
        if (!parse_u32(f[first + 3], MCM_TRADE_COMPLETED, 1, &value) || value == 1) {
            puts("INPUT_ERROR state_filter must be 0, 2 or 3"); return 0;
        }
        query.state_filter = (uint8_t)value;
    }
    mcm_trade_page page;
    mcm_client_result rc = mcm_client_list_trades(ctx->market, &query, &page);
    if (handle_result(rc, ctx->market)) FATAL(1);
    if (rc == MCM_CLIENT_OK) {
        printf("TRADES_OK count=%u next_after_id=%" PRIu32 "\n",
               (unsigned)page.count, page.next_after_id);
        if (page.count == 0) puts("(no trades on this page)");
        for (unsigned i = 0; i < page.count; i++) print_trade(&page.records[i]);
        if (page.next_after_id)
            printf("next page: trades %s %" PRIu32 " %" PRIu32 " %u %u\n",
                   query.role_filter == 1 ? "seller" : query.role_filter == 2 ? "buyer" : "all",
                   query.item_id, page.next_after_id, (unsigned)query.limit,
                   (unsigned)query.state_filter);
    }
    return 0;
}

static int cmd_confirm(cli_ctx *ctx, char **f, int n, int *exit_code) {
    if (n != 2) { puts("INPUT_ERROR usage: confirm <trade_id>"); return 0; }
    mcm_trade_id_request query = {0};
    if (!parse_u32(f[1], UINT32_MAX, 0, &query.trade_id)) {
        puts("INPUT_ERROR invalid trade_id"); return 0;
    }
    mcm_trade trade;
    mcm_client_result rc = mcm_client_confirm_trade(ctx->market, &query, &trade);
    if (handle_result(rc, ctx->market)) FATAL(1);
    if (rc == MCM_CLIENT_OK) {
        printf("CONFIRM_OK trade_id=%" PRIu32 "\n", trade.trade_id);
        print_trade(&trade);
    }
    return 0;
}

#undef FATAL

/* The launcher writes the native login fields to a private inherited pipe.
 * stdin stays attached to the terminal throughout the interactive session. */
static int read_ticket(int source, mcm_login_request *request) {
    unsigned char wire[MCM_LOGIN_REQUEST_SIZE];
    size_t done = 0;
    while (done < sizeof wire) {
        ssize_t count = read(source, wire + done, sizeof wire - done);
        if (count < 0 && errno == EINTR) continue;
        if (count <= 0) break;
        done += (size_t)count;
    }
    close(source);
    return done == sizeof wire && mcm_decode_login_request(wire, done, request) == MCM_CODEC_OK;
}

int main(int argc, char **argv) {
    int ticket_fd = -1;
    if (argc >= 3 && strcmp(argv[1], "--ticket-fd") == 0) {
        unsigned descriptor;
        if (!number(argv[2], INT_MAX, &descriptor) || descriptor <= STDERR_FILENO) {
            fprintf(stderr, "ERROR invalid ticket descriptor\n");
            return 2;
        }
        ticket_fd = (int)descriptor;
        argc -= 2;
        argv += 2;
    }
    const char *host = argc > 1 ? argv[1] : "127.0.0.1";
    unsigned port = MCM_TCP_PORT, timeout = 3000;
    if (argc == 2 && strcmp(argv[1], "--help") == 0) {
        puts("Usage: mcm-client [IPv4 [port [timeout_ms]]] (defaults: 127.0.0.1 24020 3000)");
        help(); return 0;
    }
    if (argc > 4 || (argc > 2 && !number(argv[2], 65535, &port)) ||
        (argc > 3 && !number(argv[3], 60000, &timeout))) {
        fprintf(stderr, "Usage: mcm-client [IPv4 [port [timeout_ms:1..60000]]]\n");
        return 2;
    }
    setvbuf(stdin, NULL, _IONBF, 0);
    setvbuf(stdout, NULL, _IONBF, 0);
    struct sigaction action;
    memset(&action, 0, sizeof action);
    action.sa_handler = on_signal;
    sigemptyset(&action.sa_mask);
    if (sigaction(SIGINT, &action, NULL) < 0 || sigaction(SIGTERM, &action, NULL) < 0) {
        perror("signal"); return 1;
    }
    int fd;
    mcm_io_result io = mcm_tcp_connect(host, (uint16_t)port, (int)timeout, &fd);
    if (io != MCM_IO_OK) {
        fprintf(stderr, "ERROR connect: %s\n", mcm_io_message(io)); return 1;
    }
    printf("CONNECTED %s:%u\n", host, port);
    help();
    mcm_frame_reader reader;
    mcm_frame_reader_init(&reader);
    mcm_session session = {0, 0};
    uint32_t next_id = 1;
    mcm_market_client market;
    if (mcm_client_init(&market, fd, &reader, &next_id, &session, (int)timeout)
        != MCM_CLIENT_OK) {
        fprintf(stderr, "ERROR client API initialization\n");
        close(fd);
        return 1;
    }
    cli_ctx ctx = {fd, &market};
    int exit_code = 0;
    while (!interrupted) {
        char command[512];
        int student_login = ticket_fd >= 0;
        int line = LINE_OK;
        if (student_login) {
            strcpy(command, "login");
        } else {
            printf("mcm> ");
            line = read_line(fd, command, sizeof command, 0);
        }
        if (line == LINE_LONG) { puts("INPUT_ERROR command too long"); continue; }
        if (line != LINE_OK) { exit_code = input_failure(line); break; }
        char *fields[8];
        int n = split_fields(command, fields, 8);
        if (n < 0) { puts("INPUT_ERROR too many arguments"); continue; }
        if (n == 0) { puts("INPUT_ERROR empty command"); continue; }
        const char *verb = fields[0];
        if (n != 1 && (strcmp(verb, "quit") == 0 || strcmp(verb, "help") == 0 ||
                       strcmp(verb, "status") == 0 || strcmp(verb, "login") == 0)) {
            puts("INPUT_ERROR command takes no arguments");
            continue;
        }
        if (strcmp(verb, "quit") == 0) break;
        if (strcmp(verb, "help") == 0) { help(); continue; }
        if (strcmp(verb, "status") == 0) {
            printf("STATUS authenticated=%d session_id=%" PRIu32 " user_id=%" PRIu32 "\n",
                   session.session_id != 0, session.session_id, session.user_id);
            continue;
        }
        if (strcmp(verb, "login") == 0) {
            if (next_id == 0) {
                fprintf(stderr, "ERROR request_id exhausted; reconnect\n");
                exit_code = 1; break;
            }
            mcm_login_request request = {{0}, {0}};
            if (student_login) {
                int valid = read_ticket(ticket_fd, &request);
                ticket_fd = -1;
                if (!valid) {
                    fprintf(stderr, "ERROR invalid student ticket\n");
                    exit_code = 1; break;
                }
            } else {
                printf("student_id: ");
                line = read_line(fd, request.student_id, sizeof request.student_id, 0);
                if (line == LINE_LONG) { puts("INPUT_ERROR student_id too long or contains NUL"); continue; }
                if (line != LINE_OK) { exit_code = input_failure(line); break; }
                printf("password: ");
                line = read_line(fd, request.password, sizeof request.password, 1);
                if (line == LINE_LONG) {
                    memset(&request, 0, sizeof request);
                    puts("INPUT_ERROR password too long or contains NUL"); continue;
                }
                if (line != LINE_OK) {
                    memset(&request, 0, sizeof request);
                    exit_code = input_failure(line); break;
                }
            }
            mcm_frame response;
            uint32_t id = next_id;
            io = login_exchange(fd, &reader, &request, id, (int)timeout, &response);
            memset(&request, 0, sizeof request);
            if (io == MCM_IO_ARGUMENT) { puts("INPUT_ERROR invalid login fields"); continue; }
            next_id++;
            if (io != MCM_IO_OK) {
                fprintf(stderr, "ERROR %s\n", mcm_io_message(io));
                exit_code = 1; break;
            }
            mcm_header *header = &response.header;
            if (header->request_id != id) goto protocol_error;
            if (header->message_type == MCM_MSG_LOGIN && header->flags == MCM_FLAGS_SUCCESS) {
                mcm_login_success value;
                if (mcm_decode_login_success(response.payload, header->payload_length, &value) != MCM_CODEC_OK)
                    goto protocol_error;
                session.session_id = value.session_id;
                session.user_id = value.user_id;
                printf("LOGIN_OK session_id=%" PRIu32 " user_id=%" PRIu32 " request_id=%" PRIu32 "\n",
                       session.session_id, session.user_id, id);
            } else if (header->message_type == MCM_MSG_ERROR_RESPONSE &&
                       header->flags == MCM_FLAGS_FAILURE) {
                mcm_error_response value;
                if (mcm_decode_error_response(response.payload, header->payload_length, &value) != MCM_CODEC_OK ||
                    value.original_type != MCM_MSG_LOGIN) goto protocol_error;
                printf("LOGIN_ERROR code=%u message=%s request_id=%" PRIu32 "\n",
                       (unsigned)value.status_code, value.message, id);
                if (student_login || value.status_code == MCM_STATUS_REQUEST_ID_CONFLICT ||
                    value.status_code == MCM_STATUS_UNSUPPORTED_VERSION ||
                    value.status_code == MCM_STATUS_PAYLOAD_TOO_LARGE) { exit_code = 1; break; }
            } else goto protocol_error;
            continue;
        }
        int fatal;
        if (strcmp(verb, "post") == 0) fatal = cmd_post(&ctx, fields, n, &exit_code);
        else if (strcmp(verb, "items") == 0) fatal = cmd_items(&ctx, fields, n, &exit_code);
        else if (strcmp(verb, "offer") == 0) fatal = cmd_offer(&ctx, fields, n, &exit_code);
        else if (strcmp(verb, "offers") == 0) fatal = cmd_offers(&ctx, fields, n, &exit_code);
        else if (strcmp(verb, "accept") == 0) fatal = cmd_accept(&ctx, fields, n, &exit_code);
        else if (strcmp(verb, "agree") == 0 || strcmp(verb, "reject") == 0) fatal = cmd_decide_offer(&ctx, fields, n, &exit_code);
        else if (strcmp(verb, "trades") == 0) fatal = cmd_trades(&ctx, fields, n, &exit_code);
        else if (strcmp(verb, "confirm") == 0) fatal = cmd_confirm(&ctx, fields, n, &exit_code);
        else { puts("INPUT_ERROR unknown command; type help"); continue; }
        if (fatal) break;
        continue;
protocol_error:
        fprintf(stderr, "ERROR protocol error\n"); exit_code = 1; break;
    }
    close(fd);
    if (!exit_code) puts("BYE");
    return exit_code;
}
