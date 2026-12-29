#!/bin/sh
# Use a separate environment because the lab and Makerroom pin different clients.
set -eu
root=$(pwd)
lab=$(cd "$1/examples/maintenance" && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
uv venv --python "$(command -v python)" "$work/env"
export PATH="$work/env/bin:$PATH" PYTHONNOUSERSITE=1
unset PYTHONPATH LAB_POSTGRES
grep -v '^ledgerroom @ ' "$lab/requirements-ledger.txt" > "$work/lab.txt"
# Resolve the relative include against the lab checkout.
sed "s|^-r requirements.txt$|-r $lab/requirements.txt|" "$work/lab.txt" > "$work/install.txt"
uv pip install --python "$work/env/bin/python" "${LEDGER_WHEEL:-$root}" -r "$work/install.txt" 'psycopg[binary]==3.3.11'
uv pip check --python "$work/env/bin/python"
cd "$lab"
sh verify-ledger.sh
if [ "${LEDGER_TEST_CONSUMERS_PG:-0}" = 1 ]; then
    LAB_POSTGRES=1 sh verify-ledger.sh
fi
