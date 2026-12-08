#!/bin/sh
# Export every experiment (labs/*/lab.json) through its own container and merge the result into the platform's
# local configuration (lde-config/*.yml, adapter/stations.d/). Then recreate web and worker so LDE picks it up.
#
#   scripts/sync-labs.sh [--hardware] [compose -f options...]
#   e.g. scripts/sync-labs.sh -f compose.yaml -f compose.production.yaml
set -eu
cd "$(dirname "$0")/.."

HW=""
if [ "${1:-}" = "--hardware" ]; then HW="--hardware"; shift; fi
EXPORTS="build/exports"
rm -rf "$EXPORTS"
mkdir -p "$EXPORTS"

for manifest in labs/*/lab.json; do
    dir=$(dirname "$manifest")
    name=$(basename "$dir")
    service=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["service"])' "$manifest")
    mkdir -p "$EXPORTS/$name"
    chmod 777 "$EXPORTS/$name"
    # shellcheck disable=SC2086
    docker compose "$@" run --rm --no-deps -T -v "$PWD/$EXPORTS/$name:/export" "$service" \
        python -m "$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["export_module"])' "$manifest")" \
        --out /export $HW
done

python3 scripts/build_config.py --exports "$EXPORTS"

# LDE reads its configuration at start-up: recreate web and worker if they are running (first deployment: up does it)
if [ -n "$(docker compose "$@" ps --status running -q web 2>/dev/null)" ]; then
    docker compose "$@" up -d --no-deps --force-recreate web worker
fi
