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
if os.getenv("M50"):
    a=["plain","pg","simple","es","ledger"]
    if os.getenv("DELIVERY"): a+=["prefetch","batch"]
    a+=[m+"_prepared" for m in a]
    for v in ("b1","b2","b3"):
        if os.getenv(v.upper()):
            a.append(v)
            if os.getenv("DELIVERY") and v!="b1": a.append(v+"batch")
i=int(sys.argv[1])%len(a)
print(*(a[i:]+a[:i]))' "$i")
  for mode in $modes; do
    export PGDATABASE="bench_${i}_$mode"
    "$engine" exec "$id" createdb -U postgres "$PGDATABASE"
    if [ -n "${M50:-}" ]; then
      (
        export LR_LABEL="$mode"
        case "$mode" in *_prepared) export LR_PREPARE=1 ;; esac
        adapter=${mode%_prepared}
        case "$adapter" in
          b1) export PYTHONPATH="$B1" LR_VERSION=b1 ;;
          b2*) export PYTHONPATH="$B2" LR_VERSION=b2 ;;
          b3*) export PYTHONPATH="$B3" LR_VERSION=b3 ;;
          prefetch) export LR_PREFETCH=1 ;;
        esac
        case "$adapter" in
          *batch) export BATCH_SEND=1 BATCH=16; adapter=ledger ;;
          b1|b2|b3|prefetch) adapter=ledger ;;
        esac
        python bench.py "$adapter" "$i"
      )
    elif [ "$mode" = beta ]; then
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
