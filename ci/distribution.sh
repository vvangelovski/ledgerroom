#!/bin/sh
set -eu
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
uv build --python "$(command -v python)" --sdist --out-dir "$tmp" .
cd "$tmp"
unset PYTHONPATH
for extra in django s3; do
    uv venv --python "$(command -v python)" "$extra"
    uv pip install --python "$extra/bin/python" "ledgerroom[$extra] @ file://$(pwd)/$(basename ./*.tar.gz)"
    "$extra/bin/python" -I - "$extra" <<'PY'
from importlib.util import find_spec
import sys
import ledgerroom
if sys.argv[1] == "django":
    assert find_spec("boto3") is None
    import django
    from django.conf import settings
    settings.configure(INSTALLED_APPS=["ledgerroom.django"])
    django.setup()
    import ledgerroom.django.store
else:
    assert find_spec("django") is None
    import ledgerroom.s3
PY
done
