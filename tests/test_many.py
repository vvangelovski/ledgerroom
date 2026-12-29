from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from unittest import skipUnless, TestCase
from django.db import transaction, connection
from django.test import TransactionTestCase, override_settings
from ledgerroom import MemoryStore, Conflict, Collision
from ledgerroom.django.store import DjangoStore
from ledgerroom.django.models import SendPending
from .test_core import entry


class Contract:
    def test_partial_retry_and_input_order(self):
        db = self.store()
        items = (entry(tenant="west"), entry(), entry(2, "b"))
        self.assertEqual(db.append_many(iter(items)), items)
        self.assertEqual(db.append_many(items), items)
        self.assertEqual(db.append_many([items[-1], entry(3, "c")])[1], entry(3, "c"))
        self.assertEqual(db.read("shop", "stock"), items[1:] + (entry(3, "c"),))
        self.assertEqual(db.read("west", "stock"), items[:1])
        if hasattr(db, "pending"):
            self.assertEqual(db.pending.count(), 4)

    def test_no_partial_history(self):
        for error, bad in [
            (Conflict, entry(3, "gap")),
            (Collision, entry(2, "a")),
            (Conflict, entry(1, "b")),
        ]:
            db = self.store()
            with self.assertRaises(error):
                db.append_many([entry(tenant="a"), entry(), bad])
            self.assertEqual(db.read("a", "stock"), ())
            self.assertEqual(db.read("shop", "stock"), ())
            if hasattr(db, "pending"):
                self.assertFalse(db.pending.exists())

    def test_bounds(self):
        db = self.store()
        self.assertEqual(db.append_many([]), ())
        for limit in [True, 0, 1001, 1]:
            with self.assertRaises(ValueError):
                db.append_many([entry(), entry()], limit=limit)
        with self.assertRaises(TypeError):
            db.append_many([entry(), None])
        self.assertFalse(db.read("shop", "stock"))
        self.assertEqual(db.append_many([entry(), entry()]), (entry(), entry()))
        self.assertEqual(db.read("shop", "stock"), (entry(),))


class Memory(Contract, TestCase):
    store = MemoryStore


class Database(Contract, TransactionTestCase):
    store = DjangoStore

    def test_join_transaction(self):
        db = self.store()
        with self.assertRaises(RuntimeError):
            db.append_in_transaction(entry())
        with transaction.atomic():
            db.append_in_transaction(entry())
            self.assertEqual(db.append_in_transaction(entry()), entry())
            with self.assertRaises(Collision):
                db.append_in_transaction(replace(entry(), kind="changed"))
            self.assertTrue(transaction.get_rollback())
        self.assertFalse(db.records.exists())
        self.assertFalse(db.pending.exists())

    @override_settings(LEDGERROOM_DUAL_OUTBOX=True)
    def test_dual(self):
        db = self.store()
        items = [entry(), entry(2, "b")]
        with transaction.atomic():
            db.append_many(items)
            self.assertEqual(SendPending.objects.count(), 2)
            transaction.set_rollback(True)
        self.assertFalse(db.pending.exists())
        self.assertFalse(SendPending.objects.exists())
        db.append_many(items)
        db.append_many(items)
        self.assertEqual(db.pending.filter(archive_only=True).count(), 2)
        self.assertEqual(SendPending.objects.count(), 2)

    @skipUnless(connection.vendor == "postgresql", "PostgreSQL")
    def test_write_budget(self):
        db = self.store()
        db.append(entry())
        with transaction.atomic(), self.assertNumQueries(1):
            db.append_in_transaction(entry(2, "b"))
        with self.assertNumQueries(4):
            db.work(send=lambda e: connection.cursor().execute("SELECT 1"), limit=1)

    @skipUnless(connection.vendor == "postgresql", "PostgreSQL")
    def test_opposite_order_retries(self):
        from threading import Barrier

        gate = Barrier(2, timeout=10)
        items = (entry(), entry(tenant="other"))

        def writer(events):
            try:
                gate.wait()
                return self.store().append_many(events)
            finally:
                connection.close()

        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(
                list(pool.map(writer, [items, items[::-1]])), [items, items[::-1]]
            )
        self.assertEqual(self.store().pending.count(), 2)

    def test_ordinary_conflict_keeps_outer_block_usable(self):
        db = self.store()
        with transaction.atomic():
            db.append(entry())
            with self.assertRaises(Conflict):
                db.append_many([entry(tenant="a"), entry(4, "gap")])
            self.assertFalse(db.read("a", "stock"))
            db.append_in_transaction(entry(2, "b"))
        self.assertEqual(db.pending.count(), 2)

    def test_preserves_listeners_and_rollback(self):
        from django.db.models.signals import post_save
        from ledgerroom.django.models import Pending

        seen = []

        def fail_second(sender, instance, **kwargs):
            seen.append(instance.record.event_id)
            if len(seen) == 2:
                raise ValueError("side effect unavailable")

        post_save.connect(fail_second, sender=Pending)
        self.addCleanup(post_save.disconnect, fail_second, sender=Pending)
        db = self.store()
        with self.assertRaisesRegex(ValueError, "side effect unavailable"):
            db.append_many([entry(), entry(2, "b")])
        self.assertEqual(seen, ["a", "b"])
        self.assertFalse(db.pending.exists())
        self.assertFalse(db.records.exists())

    @skipUnless(connection.vendor == "postgresql", "PostgreSQL")
    def test_suppressed_queue_insert_aborts_group(self):
        db = self.store()
        with connection.cursor() as c:
            c.execute(
                """CREATE FUNCTION pg_temp.skip_bulk() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RETURN NULL; END $$"""
            )
            c.execute(
                """CREATE TRIGGER skip_bulk BEFORE INSERT ON ledgerroom_pending FOR EACH ROW EXECUTE FUNCTION pg_temp.skip_bulk()"""
            )
            try:
                from django.db import IntegrityError

                with self.assertRaisesRegex(IntegrityError, "Incomplete bulk write"):
                    db.append_many([entry(), entry(2, "b")])
                self.assertFalse(db.records.exists())
                self.assertFalse(db.pending.exists())
            finally:
                c.execute("DROP TRIGGER skip_bulk ON ledgerroom_pending")
                c.execute("DROP FUNCTION pg_temp.skip_bulk()")

    def test_non_contiguous_and_unicode(self):
        db = self.store()
        first = replace(entry(), stream="x,{}🚲", kind='a"b', body='{"path":"a/b"}')
        later = replace(first, revision=2, event_id="Ω")
        self.assertEqual(db.append_many([first, later]), (first, later))
        self.assertEqual(db.read(first.tenant, first.stream), (first, later))
        self.assertEqual(db.append_many([later, first]), (later, first))
        self.assertEqual(db.pending.count(), 2)
