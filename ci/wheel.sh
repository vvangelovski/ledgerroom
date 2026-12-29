#!/bin/sh
set -eu
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
uv build --python "$(command -v python)" --wheel --out-dir "$tmp" .
uv venv --python "$(command -v python)" "$tmp/env"
cd "$tmp"
unset PYTHONPATH
uv pip install --python env/bin/python ./*.whl
env/bin/python - <<'PY'
from importlib.metadata import version
import ledgerroom
assert ledgerroom.__version__==version("ledgerroom")
from ledgerroom.schema import Registry
PY
uv pip install --python env/bin/python 'Django~=5.2.0' 'boto3>=1.36,<2'
env/bin/python - <<'PY'
from django.conf import settings
import django
from django.core.management import call_command,get_commands
settings.configure(SECRET_KEY='ci',INSTALLED_APPS=['ledgerroom.django'],DATABASES={'default':{'ENGINE':'django.db.backends.sqlite3','NAME':':memory:'}})
django.setup()
call_command('migrate',verbosity=0)
assert {'ledger_health','ledger_mode','ledger_archive','ledger_checkpoint','ledger_outbox','ledger_schemas'}<=get_commands().keys()
from ledgerroom.s3 import S3Archive
from ledgerroom.django.store import DjangoStore
from ledgerroom import Event
assert DjangoStore().append(Event('a','b',1,'c','d','{}'))
print("Installed wheel passed")
PY
