#!/bin/sh
# Pass paths to the two pinned checkouts. Use an isolated environment.
set -eu
root=$(pwd)
mail=$(cd "$1" && pwd)
rooms=$(cd "$2" && pwd)
uv pip install --python "$(command -v python)" --no-deps --reinstall "$root"
export PYTHONNOUSERSITE=1
(cd "$mail" && python -m django test trial --settings=trial.settings)
(cd "$rooms/examples/makerroom-integrated" && python manage.py test integration.tests rooms.checks --settings integration.settings_rooms)
