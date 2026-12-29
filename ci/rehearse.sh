#!/bin/sh
# Run from the Ledgerroom root. All database writes target disposable instances.
set -eu
root=$(pwd)
py=$(command -v python)
work=$(mktemp -d)
engine=${LEDGER_CONTAINER_ENGINE:-podman}
id=
cleanup() {
    if [ -n "$id" ]; then "$engine" stop "$id" >/dev/null; fi
    rm -rf "$work"
}
trap cleanup EXIT
unset PYTHONPATH
sh ci/candidate.sh "$work/dist"
sh ci/candidate.sh "$work/rebuild"
cmp "$work"/dist/*.whl "$work"/rebuild/*.whl
install_wheel() {
    uv venv --python "$py" "$work/$1"
    uv pip install --python "$work/$1/bin/python" "$2" 'Django==5.2.20' 'psycopg[binary]' boto3
    uv pip check --python "$work/$1/bin/python"
}
install_wheel candidate "$work"/dist/*.whl
cd "$work"
candidate/bin/python -I "$root/ci/api_contract.py" "$root/ci/api.json"
candidate/bin/python -I - "$root" <<'PY'
import hashlib, sys, subprocess
from pathlib import Path
for artifact in sorted(Path("dist").iterdir()):
    print(artifact.name, hashlib.sha256(artifact.read_bytes()).hexdigest())
for name in ("README.md","docs/streams.md","docs/projections.md","docs/first-delivery.md","docs/adoption.md","docs/start.md","docs/batches.md","docs/schemas.md"):
    code = (Path(sys.argv[1])/name).read_text().split("```python\n",1)[1].split("```")[0]
    subprocess.run([sys.executable,"-I","-c",code],check=True)
PY
if [ "${1:-}" = postgres ]; then
    export POSTGRES_PASSWORD="$(python -c 'import secrets;print(secrets.token_hex(24))')"
    id=$("$engine" run --rm -d -e POSTGRES_PASSWORD -p 127.0.0.1::5432 docker.io/library/postgres:16-alpine)
    export PGHOST=127.0.0.1 PGUSER=postgres PGPASSWORD="$POSTGRES_PASSWORD"
    PGPORT=$("$engine" port "$id" 5432/tcp | cut -d: -f2)
    export PGPORT
    : "${PGPORT:?missing container port}"
    attempts=0
    until "$engine" exec "$id" pg_isready -h 127.0.0.1 -U postgres; do
        attempts=$((attempts+1))
        [ "$attempts" -lt 60 ] || exit 1
        sleep 1
    done
fi
for version in 7 9 beta b1; do
    case "$version" in
        b1) ref=8d99e1a0ac6e0105672739a918a3684e0a462028 ;;
        beta) ref=fc227ca990e944334524c06c0cd0a1a63fab4cfb ;;
        7) ref=e7b6e8d0e2b8ea0c6cd1ce483cc560b881c1a8c3 ;;
        9) ref=c4e26f4dcdcc226556884f7f35e2a9187322a7f7 ;;
    esac
    mkdir "src$version"
    git -C "$root" archive "$ref" >old.tar
    tar -xf old.tar -C "src$version"
    uv build --python "$py" --wheel --out-dir "$work/dist$version" "src$version"
    install_wheel "old$version" "$work/dist$version/"*.whl
    mkdir "run$version"
    (
        cd "run$version"
        old="$work/old$version/bin/python"
        new="$work/candidate/bin/python"
        app="$root/ci/consumer.py"
        if [ "$version" = beta ] || [ "$version" = b1 ]; then version=9; fi
        echo "Upgrade baseline $ref"
        "$old" -I "$app" seed sqlite3 "$version"
        cp orders backup
        "$new" -I "$app" candidate sqlite3 "$version"
        cp backup orders
        "$old" -I "$app" restore sqlite3 "$version"
        if [ -n "$id" ]; then
            container_command() { "$engine" exec "$id" "$@" ; }
            container_command createdb -U postgres orders
            "$old" -I "$app" seed postgresql "$version"
            container_command pg_dump -U postgres -Fc orders >backup.dump
            "$new" -I "$app" candidate postgresql "$version"
            container_command dropdb -U postgres orders
            container_command createdb -U postgres orders
            "$engine" exec -i "$id" pg_restore --exit-on-error -U postgres -d orders <backup.dump
            "$old" -I "$app" restore postgresql "$version"
            container_command dropdb -U postgres orders
        fi
    )
done

if [ -n "${LEDGER_ROOMKIT:-}" ]; then
    cd "$root"
    export LEDGER_WHEEL="$(echo "$work"/dist/*.whl)"
    if [ -n "$id" ]; then export LEDGER_TEST_CONSUMERS_PG=1; fi
    sh ci/maintenance.sh "$LEDGER_ROOMKIT"
fi

if [ -n "${LEDGER_ARTIFACTS:-}" ]; then
    mkdir "$LEDGER_ARTIFACTS"
    cp "$work"/dist/*.whl "$work"/dist/*.tar.gz "$LEDGER_ARTIFACTS/"
fi
