from concurrent.futures import ThreadPoolExecutor
from unittest import skipUnless
from django.db import connection, transaction
from django.test import TransactionTestCase, override_settings
from ledgerroom.django.delivery import _claim, RetryPolicy, queue
from ledgerroom.django.store import DjangoStore
from .test_core import entry


@skipUnless(connection.vendor == "postgresql", "PostgreSQL only")
class Claims(TransactionTestCase):
    def test_rollback(self):
        db = DjangoStore()
        db.append(entry())
        with self.assertRaises(RuntimeError), transaction.atomic():
            _claim(db.pending, RetryPolicy())
            raise RuntimeError
        row = db.pending.get()
        self.assertEqual((row.lease, row.attempts), (None, 0))

    @override_settings(LEDGERROOM_DUAL_OUTBOX=True)
    def test_locked_head(self):
        db = DjangoStore()
        for event in (entry(), entry(2, "b"), entry(tenant="other")):
            db.append(event)

        def claim():
            try:
                with connection.cursor() as c:
                    c.execute("SET lock_timeout='2s'")
                return _claim(queue("default", "send"), RetryPolicy()).record.event()
            finally:
                connection.close()

        with transaction.atomic(), ThreadPoolExecutor(1) as pool:
            send = queue("default", "send")
            send.select_for_update().order_by("pk").first()
            self.assertEqual(
                pool.submit(claim).result(timeout=5), entry(tenant="other")
            )
            self.assertEqual(
                _claim(queue("default", "archive"), RetryPolicy()).record.event(),
                entry(),
            )
