#!/bin/sh
set -eu
cd "$(dirname "$0")"
engine=${LEDGER_CONTAINER_ENGINE:-podman}
id=$("$engine" run -d --rm -p 127.0.0.1::5432 -e POSTGRES_PASSWORD=disposable docker.io/library/postgres:16-alpine)
trap '"$engine" stop "$id" >/dev/null' EXIT
PGPORT=$("$engine" port "$id" 5432/tcp | cut -d: -f2)
export PGPORT
: "${PGPORT:?no published PostgreSQL port}"
tries=0
until "$engine" exec "$id" pg_isready -h 127.0.0.1 -U postgres >/dev/null; do
  tries=$((tries+1))
  [ "$tries" -lt 60 ] || exit 1
  sleep 1
done
for i in $(seq 1 "${ROUNDS:-5}"); do
  modes=$(python -c 'import os,sys
a="plain pg simple es ledger".split()
if os.getenv("B1"): a.append("b1")
if os.getenv("BASELINE"): a.append("beta")
if os.getenv("DELIVERY") and os.getenv("BATCH"): a.append("batch")
if "batch" in a and os.getenv("M45") and os.getenv("BASELINE"): a.append("b2batch")
i=int(sys.argv[1])%len(a)
print(*(a[i:]+a[:i]))' "$i")
  for mode in $modes; do
    export PGDATABASE="bench_${i}_$mode"
    "$engine" exec "$id" createdb -U postgres "$PGDATABASE"
    if [ "$mode" = beta ]; then
      PYTHONPATH="$BASELINE" BEFORE=1 python bench.py ledger "$i"
    elif [ "$mode" = b1 ]; then
      PYTHONPATH="$B1" BEFORE=b1 python bench.py ledger "$i"
    elif [ "$mode" = b2batch ]; then
      PYTHONPATH="$BASELINE" BEFORE=1 BATCH_SEND=1 python bench.py ledger "$i"
    elif [ "$mode" = batch ]; then
      BATCH_SEND=1 python bench.py ledger "$i"
    else
      python bench.py "$mode" "$i"
    fi
  done
done
