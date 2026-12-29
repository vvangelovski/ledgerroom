#!/bin/sh
# Pass paths to the two pinned checkouts. Use an isolated environment.
set -eu
root=$(pwd)
mail=$(cd "$1" && pwd)
rooms=$(cd "$2" && pwd)
export PYTHONNOUSERSITE=1
baseline=$(grep '^ledgerroom @ ' "$rooms/compatibility/rooms.txt")
test "$baseline" = "$(grep '^ledgerroom @ ' "$mail/requirements.txt")" || {
    echo "Consumers disagree on the Ledgerroom baseline" >&2
    exit 1
}
python "$rooms/compatibility/check_rooms.py"
echo "Replacing $baseline with candidate $(git rev-parse HEAD)"
uv pip install --python "$(command -v python)" --no-deps --reinstall "$root"
uv pip check --python "$(command -v python)"
consumers() {
    (cd "$mail" && python -m django test trial --settings=trial.settings)
    (cd "$rooms/examples/makerroom-integrated" && python manage.py test integration.tests rooms.checks --settings integration.settings_rooms)
}
unset MAILROOM_POSTGRES MAKERROOM_DATABASE
consumers
if [ "${LEDGER_TEST_CONSUMERS_PG:-0}" = 1 ]; then
    export MAILROOM_POSTGRES=1 MAKERROOM_DATABASE=postgres
    consumers
fi
