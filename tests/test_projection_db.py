from django.test import TransactionTestCase
from ledgerroom.django.store import DjangoStore
from ledgerroom.django.projections import DjangoSnapshots
from .test_projections import Contract


class DatabaseProjections(Contract, TransactionTestCase):
    def setUp(self):
        self.store = DjangoStore()
        self.cache = self.fresh_cache()

    def fresh_cache(self):
        return DjangoSnapshots()

    def test_recovery_rejects_existing_cache(self):
        from ledgerroom.django.recovery import restore
        from ledgerroom.django.models import ProjectionState
        from ledgerroom.s3 import Unverified

        ProjectionState.objects.create(key="x", revision=1, anchor="a", body="0")
        with self.assertRaisesRegex(Unverified, "empty recovery"):
            restore(None, "x", "y", apply=True)
