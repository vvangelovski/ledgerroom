from unittest import skipUnless, skipIf
from io import StringIO
from django.db import connection, NotSupportedError, DatabaseError
from django.core.checks import run_checks
from django.core.management import call_command
from django.test import TransactionTestCase
from ledgerroom.django import guard
from ledgerroom.django.store import DjangoStore
from .test_core import entry


@skipUnless(connection.vendor == "postgresql", "PostgreSQL only")
class Guard(TransactionTestCase):
    def setUp(self):
        guard.install()
        self.addCleanup(guard.remove)

    def test_changes(self):
        db = DjangoStore()
        db.append(entry())
        with connection.cursor() as c:
            for sql in (
                "UPDATE ledgerroom_record SET kind='bad'",
                "DELETE FROM ledgerroom_record",
                "TRUNCATE ledgerroom_record CASCADE",
            ):
                with self.assertRaises(NotSupportedError):
                    c.execute(sql)
        self.assertEqual(db.read("shop", "stock"), (entry(),))

    def test_check(self):
        guard.install()
        call_command("ledger_guard", "remove", stdout=StringIO())
        self.assertTrue(guard.status()["installed"])
        with connection.cursor() as c:
            c.execute(
                "ALTER TABLE ledgerroom_record DISABLE TRIGGER ledgerroom_record_no_change"
            )
        with self.settings(LEDGERROOM_REQUIRE_GUARD=True):
            self.assertIn(
                "ledgerroom.E006", [e.id for e in run_checks(databases=["default"])]
            )
        guard.install()
        with connection.cursor() as c:
            c.execute(
                "CREATE OR REPLACE FUNCTION ledgerroom_reject_change() RETURNS trigger LANGUAGE plpgsql AS $$BEGIN RETURN NEW; END$$"
            )
        self.assertFalse(guard.status()["installed"])

    def test_app_role(self):
        from uuid import uuid4

        role = "ledger_test_" + uuid4().hex
        with connection.cursor() as c:
            c.execute(f"CREATE ROLE {role}")
            try:
                c.execute(f"GRANT SELECT,INSERT ON ledgerroom_record TO {role}")
                c.execute(f"GRANT USAGE ON SEQUENCE ledgerroom_record_id_seq TO {role}")
                c.execute(
                    f"GRANT SELECT,INSERT,UPDATE,DELETE ON ledgerroom_pending,ledgerroom_sendpending,ledgerroom_outboxmode,ledgerroom_destinationpause TO {role}"
                )
                c.execute(f"SET ROLE {role}")
                self.assertTrue(guard.status()["role_restricted"])
                store = DjangoStore()
                store.append(entry())
                self.assertEqual(store.work(send=lambda e: None)["delivered"], 1)
                with self.assertRaises(DatabaseError):
                    c.execute(
                        "ALTER TABLE ledgerroom_record DISABLE TRIGGER ledgerroom_record_no_change"
                    )
            finally:
                c.execute("RESET ROLE")
                c.execute(f"DROP OWNED BY {role}")
                c.execute(f"DROP ROLE {role}")


@skipIf(connection.vendor == "postgresql", "portable only")
class Portable(TransactionTestCase):
    def test_unsupported(self):
        self.assertFalse(guard.status()["installed"])
        with self.assertRaises(RuntimeError):
            guard.install()
