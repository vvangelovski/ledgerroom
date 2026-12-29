#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
engine=${LEDGER_CONTAINER_ENGINE:-podman}
export PGDATABASE=ledgerroom_lab
export PGPASSWORD=$(python -c 'import secrets;print(secrets.token_hex(24))')
box=$("$engine" run --rm -d -p 127.0.0.1::5432 -e POSTGRES_DB="$PGDATABASE" -e POSTGRES_PASSWORD="$PGPASSWORD" docker.io/library/postgres:16-alpine)
trap '"$engine" stop "$box" >/dev/null' EXIT
export PGHOST=127.0.0.1 PGUSER=postgres
export PYTHONPATH=$PWD
ready() {
  for i in $(seq 60); do
    # Docker can reassign an ephemeral host port on restart.
    PGPORT=$("$engine" port "$box" 5432/tcp | cut -d: -f2)
    export PGPORT
    if [ -n "$PGPORT" ] && python - <<'PYTHON'
import psycopg
try:
    with psycopg.connect(connect_timeout=2) as conn:
        conn.execute("SELECT 1")
except psycopg.OperationalError:
    raise SystemExit(1)
PYTHON
    then return 0; fi
    sleep 1
  done
  exit 1
}
ready
case "$1" in
  replay)
    : "${BASELINE:?set BASELINE to the absolute path to unpacked b2}"
    python benchmarks/lab.py ingest
    for i in $(seq 7); do
      if [ "$((i % 2))" = 0 ]; then order="b2 b3"; else order="b3 b2"; fi
      for version in $order; do
        if [ "$version" = b2 ]; then src="$BASELINE"; else src="$PWD"; fi
        PYTHONPATH="$src" python benchmarks/lab.py reader "$i" "$version"
      done
    done ;;
  restart)
    python benchmarks/lab.py seed
    "$engine" restart "$box" >/dev/null
    ready
    python benchmarks/lab.py recover ;;
  soak|contention|storage|backlog) python benchmarks/lab.py "$1" ;;
  *) exit 2 ;;
esac
