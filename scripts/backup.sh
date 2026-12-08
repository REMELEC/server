#!/usr/bin/env bash
# Backups of the server's stores, and a restore test that never touches the running stack (T4.3 O5).
#
#   scripts/backup.sh [backup]          dump MariaDB, MongoDB, Redis and the broker's data into backups/<date>/
#   scripts/backup.sh verify <dir>      restore <dir> into throwaway containers and compare the counts with the
#                                       backup's manifest: the restore is tested, the stack is not touched
#   scripts/backup.sh restore <dir>     load <dir> into the running stack (destructive: asks for RESTORE)
#
# Options (environment):
#   COMPOSE_FILES   the -f list of the stack (default: compose.yaml compose.production.yaml, plus
#                   compose.hardware.yaml when it is running)
#   BACKUP_DIR      where backups go (default: backups/, ignored by Git)
#   BACKUP_KEEP     how many backups to keep (default 14)
#   BACKUP_SECRETS  1: also secrets/, .env and lde-config/, encrypted with openssl (AES-256, PBKDF2) using the
#                   passphrase in BACKUP_PASSPHRASE_FILE. Without it the secrets are not copied: keep them
#                   elsewhere (they are needed to read the restored data: tokens, keys, passwords).
#
# The passwords never appear on a command line: every dump runs inside its own container with the credentials that
# container already holds. Run it from server/, e.g. daily from cron:
#   15 3 * * *  cd /srv/remelec/server && scripts/backup.sh >> backups/backup.log 2>&1
set -euo pipefail
cd "$(dirname "$0")/.."

action="${1:-backup}"
backup_root="${BACKUP_DIR:-backups}"
keep="${BACKUP_KEEP:-14}"
if [[ -z "${COMPOSE_FILES:-}" ]]; then
    COMPOSE_FILES="compose.yaml compose.production.yaml"
    docker compose -f compose.yaml -f compose.production.yaml -f compose.hardware.yaml ps -q mqtt-broker 2>/dev/null | grep -q . \
        && COMPOSE_FILES="$COMPOSE_FILES compose.hardware.yaml"
fi
compose() { local args=(); for f in $COMPOSE_FILES; do args+=(-f "$f"); done; docker compose "${args[@]}" "$@"; }

counts_mariadb='mariadb -uroot -p"$MARIADB_ROOT_PASSWORD" -N -e "SELECT table_schema, table_name, table_rows FROM information_schema.tables WHERE table_schema NOT IN (\"mysql\",\"sys\",\"performance_schema\",\"information_schema\") ORDER BY 1,2" | while read s t n; do echo "$s.$t $(mariadb -uroot -p"$MARIADB_ROOT_PASSWORD" -N -e "SELECT COUNT(*) FROM \`$s\`.\`$t\`")"; done'
counts_mongo='mongosh --quiet -u "$MONGO_INITDB_ROOT_USERNAME" -p "$MONGO_INITDB_ROOT_PASSWORD" --authenticationDatabase admin --eval "db.adminCommand({listDatabases:1}).databases.map(d=>d.name).filter(n=>![\"admin\",\"config\",\"local\"].includes(n)).sort().forEach(n=>{const x=db.getSiblingDB(n);x.getCollectionNames().sort().forEach(c=>print(n+\".\"+c+\" \"+x[c].countDocuments()))})"'

# keys without a TTL (sessions, leases, statuses expire on their own and change between the dump and the count)
counts_redis='redis-cli -p ${REDIS_PORT:-6379} info keyspace | awk -F"[=,]" "/^db/ {s += \$2 - \$4} END {print s + 0}"'

backup() {
    local dir="$backup_root/$(date -u +%Y%m%dT%H%M%SZ)"
    umask 077
    mkdir -p "$dir"
    echo "backup -> $dir"
    compose exec -T mariadb sh -c 'mariadb-dump -uroot -p"$MARIADB_ROOT_PASSWORD" --all-databases --single-transaction --routines --events' \
        | gzip > "$dir/mariadb.sql.gz"
    compose exec -T mongo sh -c 'mongodump -u "$MONGO_INITDB_ROOT_USERNAME" -p "$MONGO_INITDB_ROOT_PASSWORD" --authenticationDatabase admin --archive --gzip --quiet' \
        > "$dir/mongo.archive.gz"
    compose exec -T redis sh -c 'redis-cli --rdb /tmp/backup.rdb >/dev/null 2>&1 && cat /tmp/backup.rdb && rm /tmp/backup.rdb' \
        > "$dir/redis.rdb"
    if compose ps -q mqtt-broker 2>/dev/null | grep -q .; then
        compose exec -T mqtt-broker sh -c 'tar -C /mosquitto/data -czf - .' > "$dir/mqtt-data.tar.gz"
    fi
    {
        echo "{"
        echo "  \"created\": \"$(date -u +%FT%TZ)\","
        echo "  \"mariadb\": {"; compose exec -T mariadb sh -c "$counts_mariadb" | awk '{printf "%s    \"%s\": %s", (NR>1?",\n":""), $1, $2} END {print ""}'; echo "  },"
        echo "  \"mongo\": {"; compose exec -T mongo sh -c "$counts_mongo" | awk '{printf "%s    \"%s\": %s", (NR>1?",\n":""), $1, $2} END {print ""}'; echo "  },"
        echo "  \"redis_keys\": $(compose exec -T redis sh -c "$counts_redis" | tr -d '\r') "
        echo "}"
    } > "$dir/manifest.json"
    if [[ "${BACKUP_SECRETS:-0}" == 1 ]]; then
        [[ -r "${BACKUP_PASSPHRASE_FILE:-}" ]] || { echo "BACKUP_SECRETS=1 needs BACKUP_PASSPHRASE_FILE" >&2; exit 1; }
        tar -czf - secrets .env lde-config 2>/dev/null \
            | openssl enc -aes-256-cbc -pbkdf2 -iter 600000 -salt -pass "file:$BACKUP_PASSPHRASE_FILE" > "$dir/secrets.tar.gz.enc"
    fi
    (cd "$dir" && shasum -a 256 ./* > SHA256SUMS)
    # retention: the newest $keep
    ls -1d "$backup_root"/2*/ 2>/dev/null | sort -r | tail -n +"$((keep + 1))" | while read -r old; do rm -rf "$old"; done
    echo "done: $(du -sh "$dir" | cut -f1)"
}

verify() {
    local dir="$1" ok=1
    net="remelec-restore-test-$$"                       # global: the EXIT trap uses it after this function returns
    [[ -f "$dir/manifest.json" ]] || { echo "no manifest in $dir" >&2; exit 1; }
    (cd "$dir" && shasum -a 256 -c SHA256SUMS --quiet) || { echo "checksums do not match" >&2; exit 1; }
    local pw; pw="$(openssl rand -hex 16)"
    cleanup() { docker rm -f "$net-mariadb" "$net-mongo" "$net-redis" >/dev/null 2>&1 || true; docker network rm "$net" >/dev/null 2>&1 || true; }
    trap cleanup EXIT
    docker network create "$net" >/dev/null
    local mimg rimg gimg
    mimg="$(compose config --images 2>/dev/null | grep -m1 '^mariadb' || echo mariadb:11.4)"
    gimg="$(compose config --images 2>/dev/null | grep -m1 '^mongo' || echo mongo:7.0)"
    rimg="$(compose config --images 2>/dev/null | grep -m1 '^redis' || echo redis:7.2-alpine)"
    docker run -d --rm --name "$net-mariadb" --network "$net" -e MARIADB_ROOT_PASSWORD="$pw" "$mimg" >/dev/null
    docker run -d --rm --name "$net-mongo" --network "$net" -e MONGO_INITDB_ROOT_USERNAME=root -e MONGO_INITDB_ROOT_PASSWORD="$pw" "$gimg" >/dev/null
    docker run -d --rm --name "$net-redis" --network "$net" "$rimg" sleep 600 >/dev/null
    # both images first run a temporary server to initialise, then exec the real one as PID 1: wait for that one
    for i in $(seq 90); do docker exec "$net-mariadb" sh -c 'tr "\0" " " < /proc/1/cmdline | grep -q "^mariadbd" && healthcheck.sh --connect' >/dev/null 2>&1 && break; sleep 1; done
    for i in $(seq 90); do docker exec "$net-mongo" sh -c 'tr "\0" " " < /proc/1/cmdline | grep -q "^mongod"' >/dev/null 2>&1 \
        && docker exec "$net-mongo" mongosh --quiet -u root -p "$pw" --authenticationDatabase admin --eval 'db.adminCommand("ping").ok' >/dev/null 2>&1 && break; sleep 1; done
    gunzip -c "$dir/mariadb.sql.gz" | docker exec -i -e MYSQL_PWD="$pw" "$net-mariadb" mariadb -uroot
    # the users of admin stay those of the throwaway server (the backup's are restored by "restore", not here)
    docker exec -i "$net-mongo" mongorestore -u root -p "$pw" --authenticationDatabase admin --archive --gzip --quiet --drop \
        --nsExclude 'admin.*' --nsExclude 'config.*' < "$dir/mongo.archive.gz"
    docker cp "$dir/redis.rdb" "$net-redis:/data/dump.rdb" >/dev/null
    docker exec -e REDIS_PORT=6390 "$net-redis" sh -c "cd /data && redis-server --dir /data --dbfilename dump.rdb --appendonly no --port 6390 --daemonize yes >/dev/null && sleep 1 && $counts_redis" > /tmp/remelec-restore-redis.$$ 2>&1
    local got_redis; got_redis="$(tr -d '\r' < /tmp/remelec-restore-redis.$$ | tail -1)"; rm -f /tmp/remelec-restore-redis.$$
    local want got
    want="$(python3 -c 'import json,sys; m=json.load(open(sys.argv[1])); [print(k,v) for k,v in sorted(m["mariadb"].items())]' "$dir/manifest.json")"
    got="$(docker exec -e MARIADB_ROOT_PASSWORD="$pw" "$net-mariadb" sh -c "$counts_mariadb" | sort)"
    [[ "$want" == "$got" ]] && echo "mariadb: $(echo "$got" | wc -l | tr -d ' ') tables, counts match" || { echo "mariadb counts differ"; diff <(echo "$want") <(echo "$got") || true; ok=0; }
    want="$(python3 -c 'import json,sys; m=json.load(open(sys.argv[1])); [print(k,v) for k,v in sorted(m["mongo"].items())]' "$dir/manifest.json")"
    got="$(docker exec -e MONGO_INITDB_ROOT_USERNAME=root -e MONGO_INITDB_ROOT_PASSWORD="$pw" "$net-mongo" sh -c "$counts_mongo" | sort)"
    [[ "$want" == "$got" ]] && echo "mongo: $(echo "$got" | wc -l | tr -d ' ') collections, counts match" || { echo "mongo counts differ"; diff <(echo "$want") <(echo "$got") || true; ok=0; }
    want="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["redis_keys"])' "$dir/manifest.json")"
    # live state: a key or two may appear between the dump and the count
    if [[ "$want" == "$got_redis" ]]; then echo "redis: $got_redis persistent keys, count matches"
    elif [[ -n "$got_redis" ]] && (( got_redis > 0 && (want - got_redis) * (want - got_redis) <= 4 )); then
        echo "redis: $got_redis persistent keys restored, $want counted (live data, within tolerance)"
    else echo "redis persistent keys: backup $want, restored ${got_redis:-none}"; ok=0; fi
    [[ $ok == 1 ]] && echo "restore test passed: $dir" || { echo "restore test FAILED: $dir" >&2; exit 1; }
}

restore() {
    local dir="$1"
    (cd "$dir" && shasum -a 256 -c SHA256SUMS --quiet) || { echo "checksums do not match" >&2; exit 1; }
    echo "This replaces the data of the running stack ($COMPOSE_FILES) with $dir."
    read -r -p "Type RESTORE to continue: " answer
    [[ "$answer" == "RESTORE" ]] || { echo "cancelled"; exit 1; }
    gunzip -c "$dir/mariadb.sql.gz" | compose exec -T mariadb sh -c 'mariadb -uroot -p"$MARIADB_ROOT_PASSWORD"'
    compose exec -T mongo sh -c 'mongorestore -u "$MONGO_INITDB_ROOT_USERNAME" -p "$MONGO_INITDB_ROOT_PASSWORD" --authenticationDatabase admin --archive --gzip --drop --quiet' < "$dir/mongo.archive.gz"
    echo "MariaDB and MongoDB restored. Redis (sessions, leases, audit: short-lived) is not overwritten while running;"
    echo "to restore it too: stop redis, copy $dir/redis.rdb into its volume as dump.rdb with appendonly off, start it."
}

case "$action" in
    backup) backup ;;
    verify) verify "${2:?usage: backup.sh verify <dir>}" ;;
    restore) restore "${2:?usage: backup.sh restore <dir>}" ;;
    *) echo "usage: $0 [backup | verify <dir> | restore <dir>]" >&2; exit 2 ;;
esac
