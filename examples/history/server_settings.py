"""Opt-in settings for disposable local test servers only."""

import os
from .settings import *  # noqa: F403

vendor = os.environ["LEDGER_TEST_DB"]
if vendor not in ("postgresql", "mysql"):
    raise ValueError("Expected postgresql or mysql")
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends." + vendor,
        "HOST": "127.0.0.1",
        "PORT": os.environ["LEDGER_TEST_PORT"],
        "USER": os.environ["LEDGER_TEST_USER"],
        "PASSWORD": os.environ["LEDGER_TEST_PASSWORD"],
        "NAME": "ledgerroom_sandbox",
    }
}

if vendor == "mysql" and os.getenv("LEDGER_TEST_PYMYSQL") == "1":
    import pymysql

    pymysql.install_as_MySQLdb()
