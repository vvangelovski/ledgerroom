from django.db import transaction
from ledgerroom.projections import Snapshot, StaleSnapshot
from .models import ProjectionState


class DjangoSnapshots:
    def __init__(self, using="default"):
        self.using = using
        self.rows = ProjectionState.objects.using(using)

    def load(self, key):
        row = self.rows.filter(pk=key).first()
        return Snapshot(row.revision, row.anchor, row.body) if row else None

    def replace(self, key, previous, current):
        values = dict(
            revision=current.revision, anchor=current.anchor, body=current.body
        )
        with transaction.atomic(using=self.using):
            if previous is None:
                _, created = self.rows.get_or_create(key=key, defaults=values)
                if created:
                    return
            else:
                row = self.rows.select_for_update().get(key=key)
                if Snapshot(row.revision, row.anchor, row.body) == previous:
                    self.rows.filter(pk=key).update(**values)
                    return
            raise StaleSnapshot("Concurrent projection update")
