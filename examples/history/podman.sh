#!/bin/sh
set -eu
engine=${LEDGER_CONTAINER_ENGINE:-podman}
export LEDGER_TEST_PASSWORD="$(python -c 'import secrets; print(secrets.token_hex(24))')"
case "${1:-}" in
  postgresql)
    export LEDGER_TEST_USER=postgres POSTGRES_PASSWORD="$LEDGER_TEST_PASSWORD"
    id=$("$engine" run --rm -d -p 127.0.0.1::5432 -e POSTGRES_PASSWORD -e POSTGRES_DB=ledgerroom_sandbox docker.io/library/postgres:16-alpine)
    ;;
  mysql)
    export LEDGER_TEST_USER=root MYSQL_ROOT_PASSWORD="$LEDGER_TEST_PASSWORD" LEDGER_TEST_PYMYSQL=1
    id=$("$engine" run --rm -d -p 127.0.0.1::3306 -e MYSQL_ROOT_PASSWORD -e MYSQL_ROOT_HOST=% docker.io/library/mysql:8.4)
    ;;
  *) echo 'Choose postgresql or mysql' >&2; exit 2 ;;
esac
trap '"$engine" stop -t 30 "$id" >/dev/null' EXIT
export LEDGER_TEST_DB="$1"
port=$("$engine" port "$id" | cut -d: -f2)
: "${port:?No loopback port assigned}"
export LEDGER_TEST_PORT="$port"
ready() {
  if [ "$1" = postgresql ]; then
    "$engine" exec "$id" pg_isready -h 127.0.0.1 -U postgres -d ledgerroom_sandbox
  else
    "$engine" exec "$id" mysqladmin ping -h 127.0.0.1
  fi
}
tries=0
until ready "$1" >/dev/null 2>&1; do
  tries=$((tries+1))
  if [ "$tries" -ge 90 ]; then echo 'Database startup timed out' >&2; exit 1; fi
  sleep 1
done
if [ "${2:-}" = claims ]; then
  python -m django test examples.history.claims --settings=examples.history.server_settings
  exit 0
fi
if [ "${2:-}" = benchmark ]; then
  python -m django test examples.history.throughput --settings=examples.history.server_settings
  exit 0
fi
python -m django test tests examples.stock.checks examples.stock.races examples.history.checks --settings=examples.history.server_settings
