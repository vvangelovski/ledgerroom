#!/bin/sh
# Called by podman.sh cross with a disposable RustFS server.
set -eu
engine=${LEDGER_CONTAINER_ENGINE:-podman}
export POSTGRES_PASSWORD="$(python -c 'import secrets;print(secrets.token_hex(24))')"
export MYSQL_ROOT_PASSWORD="$(python -c 'import secrets;print(secrets.token_hex(24))')"
pg=$("$engine" run --rm -d -p 127.0.0.1::5432 -e POSTGRES_PASSWORD -e POSTGRES_DB=drill docker.io/library/postgres:16-alpine)
my=''
cleanup() {
  "$engine" stop "$pg" >/dev/null || true
  if [ -n "$my" ]; then "$engine" stop "$my" >/dev/null; fi
}
trap cleanup EXIT
my=$("$engine" run --rm -d -p 127.0.0.1::3306 -e MYSQL_ROOT_PASSWORD -e MYSQL_ROOT_HOST=% -e MYSQL_DATABASE=drill docker.io/library/mysql:8.4)
export DRILL_PG_PORT=$("$engine" port "$pg" 5432/tcp | cut -d: -f2)
export DRILL_MY_PORT=$("$engine" port "$my" 3306/tcp | cut -d: -f2)
tries=0
until "$engine" exec "$pg" pg_isready -h 127.0.0.1 -U postgres -d drill >/dev/null && "$engine" exec "$my" mysqladmin ping -h 127.0.0.1 >/dev/null 2>&1; do
    tries=$((tries+1))
    if [ "$tries" -ge 90 ]; then echo "Database startup timed out" >&2; exit 1; fi
    sleep 1
done
python -m examples.archive.cross
