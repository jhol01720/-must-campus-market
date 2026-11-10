CC = cc
PYTHON ?= python3
CPPFLAGS ?=
CFLAGS ?= -O2 -g
LDFLAGS ?=
LDLIBS ?=
STRICT = -std=c11 -Wall -Wextra -Werror -pedantic
INCLUDES = -D_POSIX_C_SOURCE=200809L -Iinclude -Isrc/server
SERVER_SRC = src/server/server.c src/server/connection.c src/server/session.c
SERVER_OBJ = $(SERVER_SRC:%.c=build/%.o)
# A owns these sources. Never silently link the test substitute into bin/.
COMMON_SRC ?= $(wildcard src/common/*.c)
COMMON_OBJ = $(COMMON_SRC:%.c=build/%.o)
TEST_DIR = src/server/tests

.PHONY: all server server-objects check-common clean test-server test-session test-io test-network test-b integration
all: server
server: check-common bin/mcm-server
server-objects: $(SERVER_OBJ)

check-common:
	@test -n "$(strip $(COMMON_SRC))" || { echo 'Missing A dependency: src/common/ codec implementation. Use make server-objects or make test-b; no production server built.' >&2; exit 1; }

bin/mcm-server: $(SERVER_OBJ) $(COMMON_OBJ) | check-common
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) $(STRICT) $(LDFLAGS) $^ $(LDLIBS) -o $@

build/%.o: %.c
	@mkdir -p $(@D)
	$(CC) $(CPPFLAGS) $(INCLUDES) $(CFLAGS) $(STRICT) -MMD -MP -c $< -o $@

build/tests/server-stub: $(SERVER_SRC) $(TEST_DIR)/codec_stub.c include/protocol.h src/server/connection.h src/server/session.h
	@mkdir -p $(@D)
	$(CC) $(CPPFLAGS) $(INCLUDES) $(CFLAGS) $(STRICT) -DMCM_TEST_CODEC $(LDFLAGS) $(SERVER_SRC) $(TEST_DIR)/codec_stub.c $(LDLIBS) -o $@

test-server: build/tests/server-stub

build/tests/test-session: src/server/session.c $(TEST_DIR)/test_session.c src/server/session.h include/protocol.h
	@mkdir -p $(@D)
	$(CC) $(CPPFLAGS) $(INCLUDES) $(CFLAGS) $(STRICT) $(LDFLAGS) src/server/session.c $(TEST_DIR)/test_session.c $(LDLIBS) -o $@

build/tests/connection-fault.o: src/server/connection.c src/server/connection.h src/server/session.h include/protocol.h
	@mkdir -p $(@D)
	$(CC) $(CPPFLAGS) $(INCLUDES) $(CFLAGS) $(STRICT) -Dsend=test_send -Drecv=test_recv -c $< -o $@

build/tests/test-io: build/tests/connection-fault.o src/server/session.c $(TEST_DIR)/codec_stub.c $(TEST_DIR)/test_io.c
	$(CC) $(CPPFLAGS) $(INCLUDES) $(CFLAGS) $(STRICT) $(LDFLAGS) $^ $(LDLIBS) -o $@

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

clean:
	rm -rf build bin/mcm-server

-include $(SERVER_OBJ:.o=.d) $(COMMON_OBJ:.o=.d)
