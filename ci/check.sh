#!/bin/sh
set -eu
python ci/docs.py
ruff check ledgerroom tests examples
ruff format --check ledgerroom tests examples
python -S -m unittest tests.test_core tests.test_schema tests.test_wire tests.test_projections tests.test_schema_shapes tests.test_strict_projections
python -m ci.projection_contract
python -m django test tests --settings=tests.settings
python -m django makemigrations --check --dry-run --settings=tests.settings
sh ci/wheel.sh
if [ "${1:-}" = full ]; then
  python -m django test tests examples.stock.checks examples.history.checks --settings=examples.history.settings
  sh examples/history/podman.sh postgresql
  sh examples/history/podman.sh mysql
  sh examples/archive/podman.sh drill
fi
