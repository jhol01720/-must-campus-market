#!/bin/sh
# Run from any working directory. No network beyond temporary loopback sockets.
set -eu
cd "$(dirname "$0")/.."
sanitize=0
require_cli=0
for arg in "$@"; do
    case "$arg" in
        --sanitize) sanitize=1 ;;
        --require-cli) require_cli=1 ;;
        *) echo 'Usage: sh scripts/test_stage2_client.sh [--sanitize] [--require-cli]' >&2; exit 2 ;;
    esac
done
if [ "$sanitize" -eq 1 ]; then
    make test-stage2-starter-sanitize
    client=./build/tests/client-sanitize
else
    make test-stage2-starter
    client=./bin/mcm-client
fi
if [ "$require_cli" -eq 1 ]; then
    "${PYTHON:-python3}" tests/test_stage2_cli.py "$client"
else
    echo 'STARTER PASS: B codecs/API/mock checked. A stage-2 CLI acceptance not run.'
    echo 'After implementing all 8 commands, add --require-cli (also with --sanitize).'
fi
