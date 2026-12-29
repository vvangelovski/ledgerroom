#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
engine=${LEDGER_CONTAINER_ENGINE:-podman}
export PGDATABASE=ledgerroom_lab
export PGPASSWORD=$(python -c 'import secrets;print(secrets.token_hex(24))')
extra=""
if [ "$1" = profile ]; then
  extra="-c shared_preload_libraries=pg_stat_statements -c pg_stat_statements.track_planning=on"
fi
box=$("$engine" run --rm -d -p 127.0.0.1::5432 -e POSTGRES_DB="$PGDATABASE" -e POSTGRES_PASSWORD="$PGPASSWORD" docker.io/library/postgres:16-alpine $extra)
trap '"$engine" stop "$box" >/dev/null' EXIT
export PGHOST=127.0.0.1 PGUSER=postgres
export PYTHONPATH=${LAB_SOURCE:-$PWD}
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
  profile) python benchmarks/profile_pg.py profile ;;
  paths) python benchmarks/write_paths.py paths ;;
  replay)
    : "${BASELINE:?set BASELINE to an unpacked prior wheel}"
    previous=b2; current=b3; rounds=7
    if [ -n "${M50:-}" ]; then previous=b3; current=b4; rounds=11; fi
    python benchmarks/lab.py ingest
    for i in $(seq "$rounds"); do
      if [ "$((i % 2))" = 0 ]; then order="$previous $current"; else order="$current $previous"; fi
      for version in $order; do
        if [ "$version" = "$previous" ]; then src="$BASELINE"; else src="$PYTHONPATH"; fi
        PYTHONPATH="$src" python benchmarks/lab.py reader "$i" "$version"
      done
    done ;;
  restart)
    python benchmarks/lab.py seed
    "$engine" restart "$box" >/dev/null
    ready
    python benchmarks/lab.py recover ;;
  soak|contention|storage|backlog|churn) python benchmarks/lab.py "$1" ;;
  *) exit 2 ;;
esac
