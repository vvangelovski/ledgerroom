#!/bin/sh
set -eu
cd "$(dirname "$0")"
id=$(podman run -d --rm -p 127.0.0.1::5432 -e POSTGRES_PASSWORD=disposable docker.io/library/postgres:16-alpine)
trap 'podman stop "$id" >/dev/null' EXIT
export PGPORT=$(podman port "$id" 5432/tcp | cut -d: -f2)
until podman exec "$id" pg_isready -h 127.0.0.1 -U postgres >/dev/null; do sleep 1; done
for i in $(seq 1 "${ROUNDS:-5}"); do
  for mode in $(python -c "a='plain pg simple es ledger'.split(); print(*(a[$i%5:]+a[:$i%5]))"); do
    export PGDATABASE="bench_${i}_$mode"
    podman exec "$id" createdb -U postgres "$PGDATABASE"
    python bench.py "$mode" "$i"
  done
done
