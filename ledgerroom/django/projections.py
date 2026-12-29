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


def inspect_projection(
    projection, tenant, stream, *, using="default", verify=False, batch=500
):
    """Inspect position or compare the entire saved prefix, without updating it."""
    from .store import DjangoStore

    store = DjangoStore(using)
    snapshots = DjangoSnapshots(using)
    key = projection.key(tenant, stream)
    saved = snapshots.load(key)
    head = store.projection_head(tenant, stream)
    status = "missing"
    if saved is not None:
        if saved.revision > head:
            status = "ahead"
        else:
            status = "behind" if saved.revision < head else "at_head"
            if verify:

                class Prefix:
                    projection_page = store.projection_page

                    def projection_head(self, tenant, stream):
                        return saved.revision

                replay = projection.run(Prefix(), tenant, stream, batch=batch)
                if saved != replay:
                    status = "inconsistent"
                elif status == "at_head":
                    status = "verified"
    if saved != snapshots.load(key) or head != store.projection_head(tenant, stream):
        raise StaleSnapshot("Source or snapshot changed during inspection")
    return dict(
        name=projection.name,
        version=projection.version,
        head=head,
        revision=saved.revision if saved else None,
        status=status,
    )


def resume_rebuild(
    projection, tenant, stream, *, generation, using="default", batch=500
):
    """Checkpoint a rebuild separately and publish only after a verified replay."""
    from .store import DjangoStore
    from ledgerroom.projections import encode
    from hashlib import sha256

    if not isinstance(generation, str) or not generation or len(generation) > 128:
        raise ValueError("Supply a stable rebuild generation")
    store = DjangoStore(using)
    cache = DjangoSnapshots(using)
    key = projection.key(tenant, stream)
    previous = cache.load(key)

    # Separate namespace even when a caller uses a similar projection name.
    class Staging:
        def load(self, ignored):
            return cache.load(stage_key)

        def replace(self, ignored, old, new):
            cache.replace(stage_key, old, new)

    stage_key = "r" + sha256(encode([key, generation]).encode()).hexdigest()[1:]
    candidate = projection.run(store, tenant, stream, snapshots=Staging(), batch=batch)

    class Prefix:
        projection_page = store.projection_page

        def projection_head(self, tenant, stream):
            return candidate.revision

    if previous and previous.revision > candidate.revision:
        raise StaleSnapshot("Source truncated")
    if projection.run(Prefix(), tenant, stream, batch=batch) != candidate:
        raise StaleSnapshot("Rebuild verification failed")
    with transaction.atomic(using=using):
        cache.replace(key, previous, candidate)
        if not candidate.revision:
            return candidate
        deleted, _ = cache.rows.filter(
            pk=stage_key,
            revision=candidate.revision,
            anchor=candidate.anchor,
            body=candidate.body,
        ).delete()
        if deleted != 1:
            raise StaleSnapshot("Concurrent rebuild")
    return candidate
