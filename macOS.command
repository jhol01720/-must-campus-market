#!/bin/bash
set -e
here="$(cd -- "$(dirname -- "$0")" && pwd -P)"
if [[ ! -f "$here/Project/scripts/start_market.sh" || ! -f "$here/Project/SHA256SUMS.txt" ]]; then
    printf '%s\n' 'Extract the entire ZIP and keep the Project folder next to this launcher.' >&2
    exit 1
fi
cd -- "$here/Project"
exec /bin/bash scripts/start_market.sh "$@"
