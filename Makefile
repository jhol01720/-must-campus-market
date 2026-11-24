CC = cc
PYTHON ?= python3
CPPFLAGS ?=
CFLAGS ?= -O2 -g
LDFLAGS ?=
LDLIBS ?=
ifeq ($(shell uname -s),Linux)
LDLIBS += -lcrypto
endif
STRICT = -std=c11 -Wall -Wextra -Werror -pedantic
INCLUDES = -D_POSIX_C_SOURCE=200809L -Iinclude -Isrc/server
PERSIST_SRC = src/server/snapshot.c src/server/market_runtime.c
SERVER_SRC = $(PERSIST_SRC) src/server/server.c src/server/connection.c src/server/session.c src/server/market_store.c src/server/enhanced.c src/server/deals.c src/server/accounts.c
SERVER_HEADERS = $(wildcard src/server/*.h)
SERVER_OBJ = $(SERVER_SRC:%.c=build/%.o)
# Shared production codecs. Never link the test substitute into bin/.
COMMON_SRC ?= $(wildcard src/common/*.c)
COMMON_OBJ = $(COMMON_SRC:%.c=build/%.o)
COMMON_HEADERS = $(wildcard include/*.h)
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

.PHONY: all server server-objects check-common clean test-server test-session test-io test-network test-b integration check-contract test-protocol test-protocol-sanitize test test-sanitize
.PHONY: client test-frame test-net-io test-client test-stage1
all: server client
.PHONY: test-core test-core-sanitize
test-core: test-stage4
test-core-sanitize: test-stage4-sanitize
server: check-common bin/mcm-server
client: bin/mcm-client
server-objects: $(SERVER_OBJ)

check-common:
	@test -n "$(strip $(COMMON_SRC))" || { echo 'Missing common dependency: src/common/ codec implementation. Use make server-objects or make test-b; no production server built.' >&2; exit 1; }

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
test-b: server-objects test-session test-io test-network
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
test-stage1: test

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

# Stage 2 starter: real C codecs/API plus an independent Python mock service.
MARKET_CODEC_SRC = src/common/protocol.c src/common/market_protocol.c tests/test_market_protocol.c
MARKET_API_TEST_SRC = $(COMMON_SRC) src/client/market_api.c tests/client_market_probe.c
.PHONY: test-stage2-codec test-stage2-api test-stage2-starter test-stage2-starter-sanitize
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
test-stage2-codec: build/tests/test-market-protocol
	./build/tests/test-market-protocol
	$(PYTHON) tests/test_market_vectors.py ./build/tests/test-market-protocol
test-stage2-api: build/tests/client-market-probe client
	$(PYTHON) tests/test_client_market.py ./build/tests/client-market-probe ./bin/mcm-client
test-stage2-starter: test-stage2-codec test-stage2-api
	$(PYTHON) tests/test_stage2_mock.py
test-stage2-starter-sanitize: build/tests/test-market-protocol-sanitize build/tests/client-market-probe-sanitize build/tests/client-sanitize
	./build/tests/test-market-protocol-sanitize
	$(PYTHON) tests/test_market_vectors.py ./build/tests/test-market-protocol-sanitize
	$(PYTHON) tests/test_client_market.py ./build/tests/client-market-probe-sanitize ./build/tests/client-sanitize
	$(PYTHON) tests/test_stage2_mock.py

# B's production business service. Interactive integration has separate targets.
MARKET_STORE_TEST_SRC = src/server/session.c src/server/market_store.c src/server/enhanced.c src/server/deals.c src/server/accounts.c src/common/protocol.c src/common/market_protocol.c $(TEST_DIR)/test_market_store.c
.PHONY: test-stage2-server test-stage2-server-sanitize
build/tests/test-market-store: $(MARKET_STORE_TEST_SRC) $(COMMON_HEADERS) $(SERVER_HEADERS) Makefile
	@mkdir -p $(@D)
	$(CC) $(CPPFLAGS) $(INCLUDES) $(CFLAGS) $(STRICT) $(LDFLAGS) $(MARKET_STORE_TEST_SRC) $(LDLIBS) -o $@
build/tests/test-market-store-sanitize: $(MARKET_STORE_TEST_SRC) $(COMMON_HEADERS) $(SERVER_HEADERS) Makefile
	@mkdir -p $(@D)
	$(CC) $(CPPFLAGS) $(INCLUDES) $(STRICT) $(SANITIZERS) $(LDFLAGS) $(MARKET_STORE_TEST_SRC) $(LDLIBS) -o $@
test-stage2-server: server test-io build/tests/test-market-store build/tests/client-market-probe
	./build/tests/test-market-store
	$(PYTHON) tests/test_stage2_server.py ./bin/mcm-server ./build/tests/client-market-probe
build/tests/connection-fault-sanitize.o: src/server/connection.c $(SERVER_HEADERS) $(COMMON_HEADERS) $(IO_FAULT_HEADER) Makefile
	@mkdir -p $(@D)
	$(CC) $(CPPFLAGS) $(INCLUDES) $(STRICT) $(SANITIZERS) $(IO_FAULT_FLAGS) -c $< -o $@
build/tests/test-io-sanitize: build/tests/connection-fault-sanitize.o src/server/session.c src/server/market_store.c src/server/enhanced.c src/server/deals.c src/server/accounts.c $(PERSIST_SRC) src/common/udp_event.c src/common/protocol.c src/common/market_protocol.c $(TEST_DIR)/test_io.c $(COMMON_HEADERS) $(SERVER_HEADERS) Makefile
	$(CC) $(CPPFLAGS) $(INCLUDES) $(STRICT) $(SANITIZERS) $(LDFLAGS) $(filter %.c %.o,$^) $(LDLIBS) -o $@
test-stage2-server-sanitize: build/tests/server-sanitize build/tests/test-market-store-sanitize build/tests/client-market-probe-sanitize build/tests/test-io-sanitize
	./build/tests/test-io-sanitize
	./build/tests/test-market-store-sanitize
	$(PYTHON) tests/test_stage2_server.py ./build/tests/server-sanitize ./build/tests/client-market-probe-sanitize

.PHONY: test-stage2-integration test-stage2-integration-sanitize test-stage2 test-stage2-sanitize
test-stage2-integration: server client
	$(PYTHON) tests/test_stage2_integration.py ./bin/mcm-server ./bin/mcm-client
test-stage2-integration-sanitize: build/tests/server-sanitize build/tests/client-sanitize
	$(PYTHON) tests/test_stage2_integration.py ./build/tests/server-sanitize ./build/tests/client-sanitize
test-stage2: test-stage1 test-stage2-starter test-stage2-server test-stage2-integration
	$(PYTHON) tests/test_stage2_cli.py ./bin/mcm-client
test-stage2-sanitize: test-sanitize test-stage2-starter-sanitize test-stage2-server-sanitize test-stage2-integration-sanitize
	$(PYTHON) tests/test_stage2_cli.py ./build/tests/client-sanitize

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
test-stage2: test-io-fortify

# Stage 3 starter dependencies and A's separate acceptance gate.
UDP_SRC = src/common/udp_event.c src/common/market_protocol.c
UDP_HEADERS = include/udp_event.h include/protocol.h include/market.h
.PHONY: udp-listener udp-listener-sanitize test-stage3-deps test-stage3-deps-sanitize test-stage3-listener test-stage3-listener-sanitize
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
test-stage3-deps: udp-listener build/tests/test-udp-event
	./build/tests/test-udp-event
	$(PYTHON) tests/test_stage3_tools.py ./build/tests/test-udp-event
test-stage3-deps-sanitize: udp-listener-sanitize build/tests/test-udp-event-sanitize
	./build/tests/test-udp-event-sanitize
	$(PYTHON) tests/test_stage3_tools.py ./build/tests/test-udp-event-sanitize
test-stage3-listener: udp-listener
	$(PYTHON) tests/test_udp_listener.py ./bin/mcm-udp-listener
test-stage3-listener-sanitize: udp-listener-sanitize
	$(PYTHON) tests/test_udp_listener.py ./build/tests/udp-listener-sanitize

# B-only stage 3 checks; no dependency on A's listener implementation.
SNAPSHOT_TEST_SRC = src/server/tests/test_snapshot.c src/server/market_store.c src/server/enhanced.c src/server/deals.c src/server/accounts.c src/server/session.c $(PERSIST_SRC) src/common/protocol.c $(UDP_SRC)
.PHONY: test-stage3-b test-stage3-b-sanitize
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
test-stage3-b: server build/tests/server-persistence-fault build/tests/test-snapshot
	./build/tests/test-snapshot
	$(PYTHON) tests/test_stage3_server.py ./bin/mcm-server ./build/tests/server-persistence-fault
test-stage3-b-sanitize: build/tests/server-sanitize build/tests/server-persistence-fault-sanitize build/tests/test-snapshot-sanitize build/tests/test-session-sanitize
	./build/tests/test-session-sanitize
	./build/tests/test-snapshot-sanitize
	$(PYTHON) tests/test_stage3_server.py ./build/tests/server-sanitize ./build/tests/server-persistence-fault-sanitize

# B's delivery-integration checks for listener error paths.
LISTENER_FAULT_SRC = tests/test_udp_listener_faults.c $(UDP_SRC)
.PHONY: test-stage3-listener-faults test-stage3-listener-faults-sanitize
build/tests/udp-listener-faults: $(LISTENER_FAULT_SRC) src/client/udp_listener.c $(UDP_HEADERS) Makefile
	@mkdir -p $(@D)
	$(CC) $(CPPFLAGS) $(INCLUDES) $(CFLAGS) $(STRICT) $(LDFLAGS) $(LISTENER_FAULT_SRC) $(LDLIBS) -o $@
build/tests/udp-listener-faults-sanitize: $(LISTENER_FAULT_SRC) src/client/udp_listener.c $(UDP_HEADERS) Makefile
	@mkdir -p $(@D)
	$(CC) $(CPPFLAGS) $(INCLUDES) $(STRICT) $(SANITIZERS) $(LDFLAGS) $(LISTENER_FAULT_SRC) $(LDLIBS) -o $@
test-stage3-listener-faults: build/tests/udp-listener-faults
	$(PYTHON) tests/test_udp_listener_faults.py ./build/tests/udp-listener-faults
test-stage3-listener-faults-sanitize: build/tests/udp-listener-faults-sanitize
	$(PYTHON) tests/test_udp_listener_faults.py ./build/tests/udp-listener-faults-sanitize

.PHONY: test-stage3-integration test-stage3-integration-sanitize test-stage3 test-stage3-sanitize
test-stage3-integration: all udp-listener build/tests/server-persistence-fault
	$(PYTHON) tests/test_stage3_integration.py ./bin/mcm-server ./bin/mcm-client ./bin/mcm-udp-listener ./build/tests/server-persistence-fault
test-stage3-integration-sanitize: build/tests/server-sanitize build/tests/client-sanitize udp-listener-sanitize build/tests/server-persistence-fault-sanitize
	$(PYTHON) tests/test_stage3_integration.py ./build/tests/server-sanitize ./build/tests/client-sanitize ./build/tests/udp-listener-sanitize ./build/tests/server-persistence-fault-sanitize
test-stage3: test-stage3-deps test-stage3-listener test-stage3-listener-faults test-stage3-b test-stage3-integration
test-stage3-sanitize: test-stage3-deps-sanitize test-stage3-listener-sanitize test-stage3-listener-faults-sanitize test-stage3-b-sanitize test-stage3-integration-sanitize

# Stage 4: extra accounts exist only in separate test executables.
.PHONY: test-stage4-starter test-stage4-starter-sanitize test-stage4-concurrency test-stage4-concurrency-sanitize
build/tests/server-stage4: $(SERVER_SRC) $(COMMON_SRC) $(COMMON_HEADERS) $(SERVER_HEADERS) Makefile
	@mkdir -p $(@D)
	$(CC) $(CPPFLAGS) $(INCLUDES) $(CFLAGS) $(STRICT) -DMCM_TEST_STAGE4_ACCOUNTS $(LDFLAGS) $(filter %.c,$^) $(LDLIBS) -o $@
build/tests/server-stage4-sanitize: $(SERVER_SRC) $(COMMON_SRC) $(COMMON_HEADERS) $(SERVER_HEADERS) Makefile
	@mkdir -p $(@D)
	$(CC) $(CPPFLAGS) $(INCLUDES) $(STRICT) $(SANITIZERS) -DMCM_TEST_STAGE4_ACCOUNTS $(LDFLAGS) $(filter %.c,$^) $(LDLIBS) -o $@
test-stage4-starter: server build/tests/server-stage4
	$(PYTHON) tests/test_stage4_starter.py ./build/tests/server-stage4 ./bin/mcm-server
test-stage4-starter-sanitize: build/tests/server-sanitize build/tests/server-stage4-sanitize
	$(PYTHON) tests/test_stage4_starter.py ./build/tests/server-stage4-sanitize ./build/tests/server-sanitize
test-stage4-concurrency: build/tests/server-stage4
	$(PYTHON) scripts/run_stage4_concurrency.py ./build/tests/server-stage4
test-stage4-concurrency-sanitize: build/tests/server-stage4-sanitize
	$(PYTHON) scripts/run_stage4_concurrency.py ./build/tests/server-stage4-sanitize

.PHONY: demo-stage4 demo-stage4-sanitize test-stage4-b test-stage4-b-sanitize test-stage4 test-stage4-sanitize
demo-stage4: all udp-listener
	$(PYTHON) scripts/stage4_demo.py $(if $(DEMO_OUTPUT),--output "$(DEMO_OUTPUT)")
demo-stage4-sanitize: build/tests/server-sanitize build/tests/client-sanitize udp-listener-sanitize
	$(PYTHON) scripts/stage4_demo.py --server ./build/tests/server-sanitize --client ./build/tests/client-sanitize --listener ./build/tests/udp-listener-sanitize $(if $(DEMO_OUTPUT),--output "$(DEMO_OUTPUT)")
test-stage4-b: test-stage2 test-stage3 test-stage4-starter demo-stage4
test-stage4-b-sanitize: test-stage2-sanitize test-stage3-sanitize test-stage4-starter-sanitize demo-stage4-sanitize
# Final gates intentionally remain red until A's real concurrency delivery arrives.
test-stage4: test-stage4-b test-stage4-concurrency
test-stage4-sanitize: test-stage4-b-sanitize test-stage4-concurrency-sanitize
