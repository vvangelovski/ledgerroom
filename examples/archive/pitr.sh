#!/bin/sh
set -eu
engine=${LEDGER_CONTAINER_ENGINE:-podman}
export POSTGRES_PASSWORD="$(python -c 'import secrets;print(secrets.token_hex(24))')"
pg=$("$engine" run --rm -d -p 127.0.0.1::5432 -p 127.0.0.1::5433 -e POSTGRES_PASSWORD -e POSTGRES_DB=drill docker.io/library/postgres:16-alpine postgres -c archive_mode=on -c 'archive_command=cp %p /tmp/wal-%f')
trap '"$engine" stop "$pg" >/dev/null' EXIT
tries=0
until "$engine" exec "$pg" pg_isready -h 127.0.0.1 -U postgres -d drill >/dev/null; do
    tries=$((tries+1))
    if [ "$tries" -ge 90 ]; then echo "Database startup timed out" >&2; exit 1; fi
    sleep 1
done
source_port=$("$engine" port "$pg" 5432/tcp | cut -d: -f2)
target_port=$("$engine" port "$pg" 5433/tcp | cut -d: -f2)
python -m examples.archive.pitr "$engine" "$pg" "$source_port" "$target_port"
