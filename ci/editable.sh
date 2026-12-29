#!/bin/sh
# A consumer script next to a checkout named ledgerroom must see the actual package.
set -eu
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
unset PYTHONPATH
uv venv --python "$(command -v python)" "$work/env"
mkdir "$work/ledgerroom"
cp -R ledgerroom pyproject.toml README.md LICENSE "$work/ledgerroom/"
cd "$work"
uv pip install --python env/bin/python -e './ledgerroom[django]'
cat >consumer.py <<'PY'
from pathlib import Path
from importlib.metadata import version
from ledgerroom import Event, __version__
import ledgerroom
assert Path(ledgerroom.__file__).resolve() == Path("ledgerroom/ledgerroom/__init__.py").resolve()
assert version("ledgerroom") == __version__
print("Editable import passed", Event.__name__, __version__)
PY
env/bin/python consumer.py
