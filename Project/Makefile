CC = cc
PYTHON ?= python3
CPPFLAGS ?=
CFLAGS ?= -O2 -g
LDFLAGS ?=
LDLIBS ?=
LDLIBS += -lsqlite3
ifeq ($(shell uname -s),Linux)
LDLIBS += -lcrypto
endif
STRICT = -std=c11 -Wall -Wextra -Werror -pedantic
INCLUDES = -D_POSIX_C_SOURCE=200809L -Iinclude -Isrc/server
PERSIST_SRC = src/server/campus_rental.c src/server/campus_media_checks.c src/server/campus_media.c src/server/campus_contacts.c src/server/campus_move.c src/server/campus_move_deals.c src/server/campus_wishes.c src/server/campus_wanted.c src/server/campus_safety.c src/server/campus_meetings.c src/server/campus_incidents.c src/server/campus_cases.c src/server/campus_db.c src/server/snapshot.c src/server/market_runtime.c
SERVER_SRC = $(PERSIST_SRC) src/server/server.c src/server/connection.c src/server/session.c src/server/market_store.c src/server/enhanced.c src/server/deals.c src/server/accounts.c
SERVER_HEADERS = $(wildcard src/server/*.h)
SERVER_OBJ = $(SERVER_SRC:%.c=build/%.o)
# Shared production codecs. Never link the test substitute into bin/.
COMMON_SRC ?= $(wildcard src/common/*.c)
COMMON_OBJ = $(COMMON_SRC:%.c=build/%.o)
COMMON_HEADERS = $(wildcard include/*.h) include/mcm_queries.def
CLIENT_SRC = src/client/client.c src/client/market_api.c
CLIENT_OBJ = $(CLIENT_SRC:%.c=build/%.o)
FRAME_TEST_SRC = src/common/protocol.c src/common/frame.c tests/test_frame.c
NET_TEST_SRC = src/common/protocol.c src/common/frame.c tests/test_net_io.c
TEST_DIR = src/server/tests
PROTOCOL_TEST_SRC = src/common/protocol.c tests/test_protocol.c
PROTOCOL_TEST_HEADERS = include/protocol.h tests/fixtures/login/vectors.h
SANITIZERS = -O1 -g -fsanitize=address,undefined -fno-sanitize-recover=all -fno-omit-frame-pointer
IO_FAULT_HEADER = tests/io_faults.h
IO_FAULT_FLAGS = -include $(IO_FAULT_HEADER)

.PHONY: all server server-objects check-common clean test-server test-session test-io test-network test-server-components integration check-contract test-protocol test-protocol-sanitize test test-sanitize
.PHONY: client test-frame test-net-io test-client test-transport
all: server client
server: check-common bin/mcm-server
client: bin/mcm-client
server-objects: $(SERVER_OBJ)

check-common:
	@test -n "$(strip $(COMMON_SRC))" || { echo 'Missing common dependency: src/common/ codec implementation. Use make server-objects or make test-server-components; no production server built.' >&2; exit 1; }

bin/mcm-server: $(SERVER_OBJ) $(COMMON_OBJ) | check-common
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) $(STRICT) $(LDFLAGS) $^ $(LDLIBS) -o $@

bin/mcm-client: $(CLIENT_OBJ) $(COMMON_OBJ)
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) $(STRICT) $(LDFLAGS) $^ $(LDLIBS) -o $@

build/%.o: %.c
	@mkdir -p $(@D)
	$(CC) $(CPPFLAGS) $(INCLUDES) $(CFLAGS) $(STRICT) -MMD -MP -c $< -o $@

build/tests/server-stub: $(SERVER_SRC) src/common/market_protocol.c src/common/udp_event.c $(TEST_DIR)/codec_stub.c $(COMMON_HEADERS) $(SERVER_HEADERS)
	@mkdir -p $(@D)
	$(CC) $(CPPFLAGS) $(INCLUDES) $(CFLAGS) $(STRICT) -DMCM_TEST_CODEC $(LDFLAGS) $(filter %.c,$^) $(LDLIBS) -o $@

test-server: build/tests/server-stub

build/tests/test-session: src/server/session.c $(TEST_DIR)/test_session.c src/server/session.h $(COMMON_HEADERS)
	@mkdir -p $(@D)
	$(CC) $(CPPFLAGS) $(INCLUDES) $(CFLAGS) $(STRICT) $(LDFLAGS) src/server/session.c $(TEST_DIR)/test_session.c $(LDLIBS) -o $@

build/tests/connection-fault.o: src/server/connection.c $(SERVER_HEADERS) $(COMMON_HEADERS) $(IO_FAULT_HEADER) Makefile
	@mkdir -p $(@D)
	$(CC) $(CPPFLAGS) $(INCLUDES) $(CFLAGS) $(STRICT) $(IO_FAULT_FLAGS) -c $< -o $@

build/tests/test-io: build/tests/connection-fault.o src/server/session.c src/server/market_store.c src/server/enhanced.c src/server/deals.c src/server/accounts.c $(PERSIST_SRC) src/common/udp_event.c src/common/market_protocol.c $(TEST_DIR)/codec_stub.c $(TEST_DIR)/test_io.c $(COMMON_HEADERS) $(SERVER_HEADERS)
	$(CC) $(CPPFLAGS) $(INCLUDES) $(CFLAGS) $(STRICT) $(LDFLAGS) $(filter %.c %.o,$^) $(LDLIBS) -o $@

test-session: build/tests/test-session
	./build/tests/test-session
test-io: build/tests/test-io
	./build/tests/test-io
test-network: test-server
	$(PYTHON) $(TEST_DIR)/test_network.py ./build/tests/server-stub
test-server-components: server-objects test-session test-io test-network
	$(PYTHON) scripts/check_login_contract.py
integration: server
	$(PYTHON) $(TEST_DIR)/test_network.py ./bin/mcm-server

check-contract:
	$(PYTHON) scripts/check_local_contract.py

build/tests/test-protocol: $(PROTOCOL_TEST_SRC) $(PROTOCOL_TEST_HEADERS)
	@mkdir -p $(@D)
	$(CC) $(CPPFLAGS) $(INCLUDES) $(CFLAGS) $(STRICT) $(LDFLAGS) $(PROTOCOL_TEST_SRC) $(LDLIBS) -o $@

test-protocol: check-contract build/tests/test-protocol
	./build/tests/test-protocol

build/tests/test-protocol-sanitize: $(PROTOCOL_TEST_SRC) $(PROTOCOL_TEST_HEADERS) Makefile
	@mkdir -p $(@D)
	$(CC) $(CPPFLAGS) $(INCLUDES) $(STRICT) $(SANITIZERS) $(LDFLAGS) $(PROTOCOL_TEST_SRC) $(LDLIBS) -o $@

test-protocol-sanitize: check-contract build/tests/test-protocol-sanitize
	./build/tests/test-protocol-sanitize

build/tests/server-sanitize: $(SERVER_SRC) $(COMMON_SRC) $(COMMON_HEADERS) $(SERVER_HEADERS) Makefile | check-common
	@mkdir -p $(@D)
	$(CC) $(CPPFLAGS) $(INCLUDES) $(STRICT) $(SANITIZERS) $(LDFLAGS) $(SERVER_SRC) $(COMMON_SRC) $(LDLIBS) -o $@

build/tests/test-frame: $(FRAME_TEST_SRC) $(COMMON_HEADERS) tests/fixtures/login/vectors.h
	@mkdir -p $(@D)
	$(CC) $(CPPFLAGS) $(INCLUDES) $(CFLAGS) $(STRICT) $(LDFLAGS) $(FRAME_TEST_SRC) $(LDLIBS) -o $@

test-frame: check-contract build/tests/test-frame
	./build/tests/test-frame

build/tests/net-io-fault.o: src/common/net_io.c $(COMMON_HEADERS) $(IO_FAULT_HEADER) Makefile
	@mkdir -p $(@D)
	$(CC) $(CPPFLAGS) $(INCLUDES) $(CFLAGS) $(STRICT) $(IO_FAULT_FLAGS) -c $< -o $@

build/tests/test-net-io: build/tests/net-io-fault.o $(NET_TEST_SRC) $(COMMON_HEADERS)
	$(CC) $(CPPFLAGS) $(INCLUDES) $(CFLAGS) $(STRICT) $(LDFLAGS) $(filter %.c %.o,$^) $(LDLIBS) -o $@

test-net-io: build/tests/test-net-io
	./build/tests/test-net-io

test-client: server client
	$(PYTHON) tests/test_client.py ./bin/mcm-server ./bin/mcm-client

test: test-protocol test-frame test-net-io test-session test-io integration test-client
test-transport: test

build/tests/test-frame-sanitize: $(FRAME_TEST_SRC) $(COMMON_HEADERS) tests/fixtures/login/vectors.h Makefile
	@mkdir -p $(@D)
	$(CC) $(CPPFLAGS) $(INCLUDES) $(STRICT) $(SANITIZERS) $(LDFLAGS) $(FRAME_TEST_SRC) $(LDLIBS) -o $@

build/tests/net-io-fault-sanitize.o: src/common/net_io.c $(COMMON_HEADERS) $(IO_FAULT_HEADER) Makefile
	@mkdir -p $(@D)
	$(CC) $(CPPFLAGS) $(INCLUDES) $(STRICT) $(SANITIZERS) $(IO_FAULT_FLAGS) -c $< -o $@

build/tests/test-net-io-sanitize: build/tests/net-io-fault-sanitize.o $(NET_TEST_SRC) $(COMMON_HEADERS) Makefile
	$(CC) $(CPPFLAGS) $(INCLUDES) $(STRICT) $(SANITIZERS) $(LDFLAGS) $(filter %.c %.o,$^) $(LDLIBS) -o $@

build/tests/client-sanitize: $(CLIENT_SRC) $(COMMON_SRC) $(COMMON_HEADERS) Makefile
	@mkdir -p $(@D)
	$(CC) $(CPPFLAGS) $(INCLUDES) $(STRICT) $(SANITIZERS) $(LDFLAGS) $(CLIENT_SRC) $(COMMON_SRC) $(LDLIBS) -o $@

test-sanitize: test-protocol-sanitize build/tests/server-sanitize build/tests/client-sanitize build/tests/test-frame-sanitize build/tests/test-net-io-sanitize
	./build/tests/test-frame-sanitize
	./build/tests/test-net-io-sanitize
	$(PYTHON) $(TEST_DIR)/test_network.py ./build/tests/server-sanitize
	$(PYTHON) tests/test_client.py ./build/tests/server-sanitize ./build/tests/client-sanitize

clean:
	rm -rf build bin/mcm-server bin/mcm-client bin/mcm-udp-listener

-include $(SERVER_OBJ:.o=.d) $(COMMON_OBJ:.o=.d) $(CLIENT_OBJ:.o=.d)

# Check the trading protocol and client API against an independent mock service.
MARKET_CODEC_SRC = src/common/protocol.c src/common/market_protocol.c tests/test_market_protocol.c
MARKET_API_TEST_SRC = $(COMMON_SRC) src/client/market_api.c tests/client_market_probe.c
.PHONY: test-trading-codec test-trading-api test-trade-interface test-trade-interface-sanitize
build/tests/test-market-protocol: $(MARKET_CODEC_SRC) $(COMMON_HEADERS) Makefile
	@mkdir -p $(@D)
	$(CC) $(CPPFLAGS) $(INCLUDES) $(CFLAGS) $(STRICT) $(LDFLAGS) $(MARKET_CODEC_SRC) $(LDLIBS) -o $@
build/tests/test-market-protocol-sanitize: $(MARKET_CODEC_SRC) $(COMMON_HEADERS) Makefile
	@mkdir -p $(@D)
	$(CC) $(CPPFLAGS) $(INCLUDES) $(STRICT) $(SANITIZERS) $(LDFLAGS) $(MARKET_CODEC_SRC) $(LDLIBS) -o $@
build/tests/client-market-probe: $(MARKET_API_TEST_SRC) $(COMMON_HEADERS) Makefile
	@mkdir -p $(@D)
	$(CC) $(CPPFLAGS) $(INCLUDES) $(CFLAGS) $(STRICT) $(LDFLAGS) $(MARKET_API_TEST_SRC) $(LDLIBS) -o $@
build/tests/client-market-probe-sanitize: $(MARKET_API_TEST_SRC) $(COMMON_HEADERS) Makefile
	@mkdir -p $(@D)
	$(CC) $(CPPFLAGS) $(INCLUDES) $(STRICT) $(SANITIZERS) $(LDFLAGS) $(MARKET_API_TEST_SRC) $(LDLIBS) -o $@
test-trading-codec: build/tests/test-market-protocol
	./build/tests/test-market-protocol
	$(PYTHON) tests/test_market_vectors.py ./build/tests/test-market-protocol
test-trading-api: build/tests/client-market-probe client
	$(PYTHON) tests/test_client_market.py ./build/tests/client-market-probe ./bin/mcm-client
test-trade-interface: test-trading-codec test-trading-api
	$(PYTHON) tests/test_mock_server.py
test-trade-interface-sanitize: build/tests/test-market-protocol-sanitize build/tests/client-market-probe-sanitize build/tests/client-sanitize
	./build/tests/test-market-protocol-sanitize
	$(PYTHON) tests/test_market_vectors.py ./build/tests/test-market-protocol-sanitize
	$(PYTHON) tests/test_client_market.py ./build/tests/client-market-probe-sanitize ./build/tests/client-sanitize
	$(PYTHON) tests/test_mock_server.py

# Exercise the transaction service separately from the interactive client.
MARKET_STORE_TEST_SRC = src/server/session.c src/server/market_store.c src/server/enhanced.c src/server/deals.c src/server/accounts.c src/common/protocol.c src/common/market_protocol.c $(TEST_DIR)/test_market_store.c
.PHONY: test-trading-server test-trading-server-sanitize
build/tests/test-market-store: $(MARKET_STORE_TEST_SRC) $(COMMON_HEADERS) $(SERVER_HEADERS) Makefile
	@mkdir -p $(@D)
	$(CC) $(CPPFLAGS) $(INCLUDES) $(CFLAGS) $(STRICT) $(LDFLAGS) $(MARKET_STORE_TEST_SRC) $(LDLIBS) -o $@
build/tests/test-market-store-sanitize: $(MARKET_STORE_TEST_SRC) $(COMMON_HEADERS) $(SERVER_HEADERS) Makefile
	@mkdir -p $(@D)
	$(CC) $(CPPFLAGS) $(INCLUDES) $(STRICT) $(SANITIZERS) $(LDFLAGS) $(MARKET_STORE_TEST_SRC) $(LDLIBS) -o $@
test-trading-server: server test-io build/tests/test-market-store build/tests/client-market-probe
	./build/tests/test-market-store
	$(PYTHON) tests/test_market_server.py ./bin/mcm-server ./build/tests/client-market-probe
build/tests/connection-fault-sanitize.o: src/server/connection.c $(SERVER_HEADERS) $(COMMON_HEADERS) $(IO_FAULT_HEADER) Makefile
	@mkdir -p $(@D)
	$(CC) $(CPPFLAGS) $(INCLUDES) $(STRICT) $(SANITIZERS) $(IO_FAULT_FLAGS) -c $< -o $@
build/tests/test-io-sanitize: build/tests/connection-fault-sanitize.o src/server/session.c src/server/market_store.c src/server/enhanced.c src/server/deals.c src/server/accounts.c $(PERSIST_SRC) src/common/udp_event.c src/common/protocol.c src/common/market_protocol.c $(TEST_DIR)/test_io.c $(COMMON_HEADERS) $(SERVER_HEADERS) Makefile
	$(CC) $(CPPFLAGS) $(INCLUDES) $(STRICT) $(SANITIZERS) $(LDFLAGS) $(filter %.c %.o,$^) $(LDLIBS) -o $@
test-trading-server-sanitize: build/tests/server-sanitize build/tests/test-market-store-sanitize build/tests/client-market-probe-sanitize build/tests/test-io-sanitize
	./build/tests/test-io-sanitize
	./build/tests/test-market-store-sanitize
	$(PYTHON) tests/test_market_server.py ./build/tests/server-sanitize ./build/tests/client-market-probe-sanitize

.PHONY: test-trading-integration test-trading-integration-sanitize test-trading test-trading-sanitize
test-trading-integration: server client
	$(PYTHON) tests/test_market_integration.py ./bin/mcm-server ./bin/mcm-client
test-trading-integration-sanitize: build/tests/server-sanitize build/tests/client-sanitize
	$(PYTHON) tests/test_market_integration.py ./build/tests/server-sanitize ./build/tests/client-sanitize
test-trading: test-transport test-trade-interface test-trading-server test-trading-integration
	$(PYTHON) tests/test_market_cli.py ./bin/mcm-client
test-trading-sanitize: test-sanitize test-trade-interface-sanitize test-trading-server-sanitize test-trading-integration-sanitize
	$(PYTHON) tests/test_market_cli.py ./build/tests/client-sanitize

# Explicit optimized libc-hardening regression, even when the compiler's
# default does not enable fortification. Separate objects avoid flag mixing.
FORTIFY_TEST_FLAGS = -O2 -g -U_FORTIFY_SOURCE -D_FORTIFY_SOURCE=2
.PHONY: test-io-fortify
build/tests/net-io-fault-fortify.o: src/common/net_io.c $(COMMON_HEADERS) $(IO_FAULT_HEADER) Makefile
	@mkdir -p $(@D)
	$(CC) $(CPPFLAGS) $(INCLUDES) $(STRICT) $(FORTIFY_TEST_FLAGS) $(IO_FAULT_FLAGS) -c $< -o $@
build/tests/connection-fault-fortify.o: src/server/connection.c $(SERVER_HEADERS) $(COMMON_HEADERS) $(IO_FAULT_HEADER) Makefile
	@mkdir -p $(@D)
	$(CC) $(CPPFLAGS) $(INCLUDES) $(STRICT) $(FORTIFY_TEST_FLAGS) $(IO_FAULT_FLAGS) -c $< -o $@
build/tests/test-net-io-fortify: build/tests/net-io-fault-fortify.o $(NET_TEST_SRC) $(COMMON_HEADERS) Makefile
	$(CC) $(CPPFLAGS) $(INCLUDES) $(STRICT) $(FORTIFY_TEST_FLAGS) $(LDFLAGS) $(filter %.c %.o,$^) $(LDLIBS) -o $@
build/tests/test-io-fortify: build/tests/connection-fault-fortify.o src/server/session.c src/server/market_store.c src/server/enhanced.c src/server/deals.c src/server/accounts.c $(PERSIST_SRC) src/common/udp_event.c src/common/protocol.c src/common/market_protocol.c $(TEST_DIR)/test_io.c $(COMMON_HEADERS) $(SERVER_HEADERS) Makefile
	$(CC) $(CPPFLAGS) $(INCLUDES) $(STRICT) $(FORTIFY_TEST_FLAGS) $(LDFLAGS) $(filter %.c %.o,$^) $(LDLIBS) -o $@
test-io-fortify: build/tests/test-net-io-fortify build/tests/test-io-fortify
	./build/tests/test-net-io-fortify
	./build/tests/test-io-fortify
test-trading: test-io-fortify

# Test the event format, sender and standalone UDP listener.
UDP_SRC = src/common/udp_event.c src/common/market_protocol.c
UDP_HEADERS = include/udp_event.h include/protocol.h include/market.h
.PHONY: udp-listener udp-listener-sanitize test-udp-tools test-udp-tools-sanitize test-udp-listener test-udp-listener-sanitize
bin/mcm-udp-listener: src/client/udp_listener.c $(UDP_SRC) $(UDP_HEADERS) Makefile
	@mkdir -p $(@D)
	$(CC) $(CPPFLAGS) $(INCLUDES) $(CFLAGS) $(STRICT) $(LDFLAGS) $(filter %.c,$^) $(LDLIBS) -o $@
udp-listener: bin/mcm-udp-listener
build/tests/udp-listener-sanitize: src/client/udp_listener.c $(UDP_SRC) $(UDP_HEADERS) Makefile
	@mkdir -p $(@D)
	$(CC) $(CPPFLAGS) $(INCLUDES) $(STRICT) $(SANITIZERS) $(LDFLAGS) $(filter %.c,$^) $(LDLIBS) -o $@
udp-listener-sanitize: build/tests/udp-listener-sanitize
build/tests/test-udp-event: tests/test_udp_event.c $(UDP_SRC) $(UDP_HEADERS) Makefile
	@mkdir -p $(@D)
	$(CC) $(CPPFLAGS) $(INCLUDES) $(CFLAGS) $(STRICT) $(LDFLAGS) $(filter %.c,$^) $(LDLIBS) -o $@
build/tests/test-udp-event-sanitize: tests/test_udp_event.c $(UDP_SRC) $(UDP_HEADERS) Makefile
	@mkdir -p $(@D)
	$(CC) $(CPPFLAGS) $(INCLUDES) $(STRICT) $(SANITIZERS) $(LDFLAGS) $(filter %.c,$^) $(LDLIBS) -o $@
test-udp-tools: udp-listener build/tests/test-udp-event
	./build/tests/test-udp-event
	$(PYTHON) tests/test_udp_tools.py ./build/tests/test-udp-event
test-udp-tools-sanitize: udp-listener-sanitize build/tests/test-udp-event-sanitize
	./build/tests/test-udp-event-sanitize
	$(PYTHON) tests/test_udp_tools.py ./build/tests/test-udp-event-sanitize
test-udp-listener: udp-listener
	$(PYTHON) tests/test_udp_listener.py ./bin/mcm-udp-listener
test-udp-listener-sanitize: udp-listener-sanitize
	$(PYTHON) tests/test_udp_listener.py ./build/tests/udp-listener-sanitize

# Check persistence and outgoing notifications with a loopback receiver.
SNAPSHOT_TEST_SRC = src/server/tests/test_snapshot.c src/server/market_store.c src/server/enhanced.c src/server/deals.c src/server/accounts.c src/server/session.c $(PERSIST_SRC) src/common/protocol.c $(UDP_SRC)
.PHONY: test-snapshot-and-notifications test-snapshot-and-notifications-sanitize
build/tests/test-snapshot: $(SNAPSHOT_TEST_SRC) $(COMMON_HEADERS) $(SERVER_HEADERS) Makefile
	@mkdir -p $(@D)
	$(CC) $(CPPFLAGS) $(INCLUDES) $(CFLAGS) $(STRICT) -DMCM_TEST_PERSISTENCE $(LDFLAGS) $(filter %.c,$^) $(LDLIBS) -o $@
build/tests/test-snapshot-sanitize: $(SNAPSHOT_TEST_SRC) $(COMMON_HEADERS) $(SERVER_HEADERS) Makefile
	@mkdir -p $(@D)
	$(CC) $(CPPFLAGS) $(INCLUDES) $(STRICT) $(SANITIZERS) -DMCM_TEST_PERSISTENCE $(LDFLAGS) $(filter %.c,$^) $(LDLIBS) -o $@
build/tests/server-persistence-fault: $(SERVER_SRC) $(COMMON_SRC) $(COMMON_HEADERS) $(SERVER_HEADERS) Makefile
	@mkdir -p $(@D)
	$(CC) $(CPPFLAGS) $(INCLUDES) $(CFLAGS) $(STRICT) -DMCM_TEST_PERSISTENCE $(LDFLAGS) $(filter %.c,$^) $(LDLIBS) -o $@
build/tests/server-persistence-fault-sanitize: $(SERVER_SRC) $(COMMON_SRC) $(COMMON_HEADERS) $(SERVER_HEADERS) Makefile
	@mkdir -p $(@D)
	$(CC) $(CPPFLAGS) $(INCLUDES) $(STRICT) $(SANITIZERS) -DMCM_TEST_PERSISTENCE $(LDFLAGS) $(filter %.c,$^) $(LDLIBS) -o $@
build/tests/test-session-sanitize: src/server/session.c $(TEST_DIR)/test_session.c $(COMMON_HEADERS) $(SERVER_HEADERS) Makefile
	@mkdir -p $(@D)
	$(CC) $(CPPFLAGS) $(INCLUDES) $(STRICT) $(SANITIZERS) $(LDFLAGS) $(filter %.c,$^) $(LDLIBS) -o $@
test-snapshot-and-notifications: server build/tests/server-persistence-fault build/tests/test-snapshot
	./build/tests/test-snapshot
	$(PYTHON) tests/test_persistence_and_udp.py ./bin/mcm-server ./build/tests/server-persistence-fault
test-snapshot-and-notifications-sanitize: build/tests/server-sanitize build/tests/server-persistence-fault-sanitize build/tests/test-snapshot-sanitize build/tests/test-session-sanitize
	./build/tests/test-session-sanitize
	./build/tests/test-snapshot-sanitize
	$(PYTHON) tests/test_persistence_and_udp.py ./build/tests/server-sanitize ./build/tests/server-persistence-fault-sanitize

# Exercise listener error handling.
LISTENER_FAULT_SRC = tests/test_udp_listener_faults.c $(UDP_SRC)
.PHONY: test-udp-listener-faults test-udp-listener-faults-sanitize
build/tests/udp-listener-faults: $(LISTENER_FAULT_SRC) src/client/udp_listener.c $(UDP_HEADERS) Makefile
	@mkdir -p $(@D)
	$(CC) $(CPPFLAGS) $(INCLUDES) $(CFLAGS) $(STRICT) $(LDFLAGS) $(LISTENER_FAULT_SRC) $(LDLIBS) -o $@
build/tests/udp-listener-faults-sanitize: $(LISTENER_FAULT_SRC) src/client/udp_listener.c $(UDP_HEADERS) Makefile
	@mkdir -p $(@D)
	$(CC) $(CPPFLAGS) $(INCLUDES) $(STRICT) $(SANITIZERS) $(LDFLAGS) $(LISTENER_FAULT_SRC) $(LDLIBS) -o $@
test-udp-listener-faults: build/tests/udp-listener-faults
	$(PYTHON) tests/test_udp_listener_faults.py ./build/tests/udp-listener-faults
test-udp-listener-faults-sanitize: build/tests/udp-listener-faults-sanitize
	$(PYTHON) tests/test_udp_listener_faults.py ./build/tests/udp-listener-faults-sanitize

.PHONY: test-udp-integration test-udp-integration-sanitize test-udp test-udp-sanitize
test-udp-integration: all udp-listener build/tests/server-persistence-fault
	$(PYTHON) tests/test_udp_integration.py ./bin/mcm-server ./bin/mcm-client ./bin/mcm-udp-listener ./build/tests/server-persistence-fault
test-udp-integration-sanitize: build/tests/server-sanitize build/tests/client-sanitize udp-listener-sanitize build/tests/server-persistence-fault-sanitize
	$(PYTHON) tests/test_udp_integration.py ./build/tests/server-sanitize ./build/tests/client-sanitize ./build/tests/udp-listener-sanitize ./build/tests/server-persistence-fault-sanitize
test-udp: test-udp-tools test-udp-listener test-udp-listener-faults test-snapshot-and-notifications test-udp-integration
test-udp-sanitize: test-udp-tools-sanitize test-udp-listener-sanitize test-udp-listener-faults-sanitize test-snapshot-and-notifications-sanitize test-udp-integration-sanitize

# Only the concurrency test server enables the extra accounts.
.PHONY: test-session-fixtures test-session-fixtures-sanitize test-concurrency test-concurrency-sanitize
build/tests/server-concurrency: $(SERVER_SRC) $(COMMON_SRC) $(COMMON_HEADERS) $(SERVER_HEADERS) Makefile
	@mkdir -p $(@D)
	$(CC) $(CPPFLAGS) $(INCLUDES) $(CFLAGS) $(STRICT) -DMCM_TEST_CONCURRENCY_ACCOUNTS $(LDFLAGS) $(filter %.c,$^) $(LDLIBS) -o $@
build/tests/server-concurrency-sanitize: $(SERVER_SRC) $(COMMON_SRC) $(COMMON_HEADERS) $(SERVER_HEADERS) Makefile
	@mkdir -p $(@D)
	$(CC) $(CPPFLAGS) $(INCLUDES) $(STRICT) $(SANITIZERS) -DMCM_TEST_CONCURRENCY_ACCOUNTS $(LDFLAGS) $(filter %.c,$^) $(LDLIBS) -o $@
test-session-fixtures: server build/tests/server-concurrency
	$(PYTHON) tests/test_session_fixtures.py ./build/tests/server-concurrency ./bin/mcm-server
test-session-fixtures-sanitize: build/tests/server-sanitize build/tests/server-concurrency-sanitize
	$(PYTHON) tests/test_session_fixtures.py ./build/tests/server-concurrency-sanitize ./build/tests/server-sanitize
test-concurrency: build/tests/server-concurrency
	$(PYTHON) scripts/run_concurrency.py ./build/tests/server-concurrency
test-concurrency-sanitize: build/tests/server-concurrency-sanitize
	$(PYTHON) scripts/run_concurrency.py ./build/tests/server-concurrency-sanitize

.PHONY: demo-trades demo-trades-sanitize test-transaction-flows test-transaction-flows-sanitize test-core test-core-sanitize
demo-trades: all udp-listener
	$(PYTHON) scripts/trade_demo.py $(if $(DEMO_OUTPUT),--output "$(DEMO_OUTPUT)")
demo-trades-sanitize: build/tests/server-sanitize build/tests/client-sanitize udp-listener-sanitize
	$(PYTHON) scripts/trade_demo.py --server ./build/tests/server-sanitize --client ./build/tests/client-sanitize --listener ./build/tests/udp-listener-sanitize $(if $(DEMO_OUTPUT),--output "$(DEMO_OUTPUT)")
test-transaction-flows: test-trading test-udp test-session-fixtures demo-trades
test-transaction-flows-sanitize: test-trading-sanitize test-udp-sanitize test-session-fixtures-sanitize demo-trades-sanitize
test-core: test-transaction-flows test-concurrency
test-core-sanitize: test-transaction-flows-sanitize test-concurrency-sanitize

# Run application tests in the project environment.
MARKET_PYTHON ?= .venv/bin/python

.PHONY: test-market
test-market: all udp-listener build/tests/server-persistence-fault
	$(MARKET_PYTHON) -m pytest -q -ra tests/enhanced

.PHONY: acceptance acceptance-core acceptance-recovery acceptance-business acceptance-rehearsal acceptance-load
acceptance:
	$(MARKET_PYTHON) scripts/run_acceptance.py $(if $(filter 1,$(SKIP_LOAD)),--skip-load) $(if $(filter 1,$(FULL_LOAD)),--full-load) $(if $(ACCEPTANCE_OUTPUT),--output "$(ACCEPTANCE_OUTPUT)")
acceptance-core acceptance-recovery acceptance-business acceptance-rehearsal acceptance-load:
	$(MARKET_PYTHON) scripts/run_acceptance.py --only $(@:acceptance-%=%) $(if $(filter 1,$(FULL_LOAD)),--full-load) $(if $(ACCEPTANCE_OUTPUT),--output "$(ACCEPTANCE_OUTPUT)")
