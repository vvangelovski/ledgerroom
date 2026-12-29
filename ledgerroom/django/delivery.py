"""Short database claims, external delivery and fenced acknowledgments."""

from dataclasses import asdict, dataclass
from datetime import timedelta
from uuid import uuid4
import logging
from django.utils.module_loading import import_string
from django.conf import settings
from django.db import transaction, connections
from django.db.models import Exists, OuterRef, Q, F
from django.utils import timezone
from .models import SendPending, Pending, ArchiveReceipt, DestinationPause, OutboxMode


class DestinationUnavailable(Exception):
    """A shared destination is offline. Preserve each event's retry budget."""


def outage_types():
    values = getattr(settings, "LEDGERROOM_OUTAGE_EXCEPTIONS", ())
    if not isinstance(values, (tuple, list)):
        raise ValueError("Expected exception classes")
    types = tuple(import_string(v) if isinstance(v, str) else v for v in values)
    if any(
        not isinstance(c, type) or not issubclass(c, Exception) or c is Exception
        for c in types
    ):
        raise ValueError("Use specific Exception subclasses")
    return types


def configured_mode():
    dual = getattr(settings, "LEDGERROOM_DUAL_OUTBOX", False)
    if type(dual) is not bool:
        raise ValueError("Expected boolean outbox mode")
    return dual


def check_mode(using, *, initialize=False):
    dual = configured_mode()
    modes = OutboxMode.objects.using(using)
    if initialize:
        mode, _ = modes.get_or_create(pk=1, defaults={"dual": dual})
    else:
        mode = modes.filter(pk=1).first()
    if mode is not None and mode.dual != dual:
        raise RuntimeError("Outbox mode differs from the database")
    return dual


def _unavailable(exc, archiving, extra):
    if not archiving and isinstance(exc, extra):
        return True
    if isinstance(exc, (DestinationUnavailable, ConnectionError, TimeoutError)):
        return True
    if archiving:
        try:
            from botocore.exceptions import ClientError, BotoCoreError
        except ImportError:
            return False
        if isinstance(exc, BotoCoreError):
            return True
        if isinstance(exc, ClientError):
            status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0)
            return (
                status in (401, 403, 429)
                or status >= 500
                or exc.response["Error"]["Code"]
                in ("SlowDown", "NoSuchBucket", "ExpiredToken")
            )
    return False


def _paused(using, destination):
    return (
        DestinationPause.objects.using(using)
        .filter(destination=destination, until__gt=timezone.now())
        .exists()
    )


@dataclass(frozen=True)
class RetryPolicy:
    attempts: int = 5
    lease_seconds: int = 60
    initial_seconds: int = 5
    max_seconds: int = 3600
    pause_seconds: int = 60

    def __post_init__(self):
        if any(type(n) != int or n < 1 for n in asdict(self).values()):
            raise ValueError("Positive integers required")


def queue(using, destination=None):
    db = connections[using]
    if db.vendor == "postgresql" and destination in ("archive", "send"):
        dual = configured_mode()
        with db.cursor() as c:
            c.execute(
                """SELECT (SELECT dual FROM ledgerroom_outboxmode WHERE id=1),
                EXISTS(SELECT FROM ledgerroom_pending WHERE archive_only <> %s),
                EXISTS(SELECT FROM ledgerroom_sendpending)""",
                [dual],
            )
            actual, wrong, sends = c.fetchone()
        if actual is not None and actual != dual:
            raise RuntimeError("Outbox mode differs from the database")
        if dual and wrong:
            raise RuntimeError("Drain legacy jobs before enabling dual delivery")
        if not dual and (wrong or sends):
            raise RuntimeError("Finish both queues before disabling dual delivery")
        if dual and destination == "send":
            return SendPending.objects.using(using)
        return Pending.objects.using(using).filter(archive_only=dual)
    dual = check_mode(using)
    if destination not in (None, "archive", "send") or (dual and not destination):
        raise ValueError("Specify archive or send")
    primary = Pending.objects.using(using)
    if dual:
        if primary.filter(archive_only=False).exists():
            raise RuntimeError("Drain legacy jobs before enabling dual delivery")
        if destination == "send":
            return SendPending.objects.using(using)
    elif (
        primary.filter(archive_only=True).exists()
        or SendPending.objects.using(using).exists()
    ):
        raise RuntimeError("Finish both queues before disabling dual delivery")
    return primary.filter(archive_only=dual)


def _ready(rows, now):
    earlier = rows.filter(
        record__tenant=OuterRef("record__tenant"),
        record__stream=OuterRef("record__stream"),
        record__revision__lt=OuterRef("record__revision"),
    )
    return rows.filter(
        Q(available_at=None) | Q(available_at__lte=now), dead_at=None
    ).filter(~Exists(earlier))


def _claim(rows, policy):
    if connections[rows.db].vendor == "postgresql" and policy:
        from .pg_worker import claim

        items = claim(rows, policy, "send", 1, timezone.now(), configured_mode())
        return items[0] if items else None
    return _conditional_claim(rows, policy)


def _conditional_claim(rows, policy, exclude=()):
    while True:
        now = timezone.now()
        ready = _ready(rows, now)
        if exclude:
            ready = ready.exclude(pk__in=exclude)
        item = ready.select_related("record").order_by("pk").first()
        if item is None:
            return None
        # Only one process can replace this exact observed state.
        current = rows.filter(
            pk=item.pk,
            lease=item.lease,
            available_at=item.available_at,
            attempts=item.attempts,
            dead_at=None,
        )
        if policy and item.attempts >= policy.attempts:
            if current.update(dead_at=now, lease=None, available_at=None):
                return "dead"
            continue
        item.lease = uuid4()
        item.attempts += 1
        until = now + timedelta(seconds=policy.lease_seconds if policy else 60)
        if current.update(lease=item.lease, available_at=until, attempts=item.attempts):
            return item


def _failed(rows, items, policy, archiving, stats, now):
    for item in items:
        owned = rows.filter(pk=item.pk, lease=item.lease)
        dead = bool(policy and item.attempts >= policy.attempts)
        changes = dict(lease=None, last_failure_at=now, available_at=None)
        if archiving:
            changes["archive_failures"] = F("archive_failures") + 1
        if dead:
            changes["dead_at"] = now
        elif policy:
            wait = min(
                policy.max_seconds,
                policy.initial_seconds * 2 ** min(31, item.attempts - 1),
            )
            changes["available_at"] = now + timedelta(seconds=wait)
        updated = owned.update(**changes)
        stats[("dead" if dead else "retried") if updated else "lost"] += 1


def _outage(owned, policy, destination, stats, now, total):
    with transaction.atomic(using=owned.db):
        refunded = owned.update(
            lease=None,
            available_at=None,
            attempts=F("attempts") - 1,
            last_failure_at=now,
        )
        stats["lost"] += total - refunded
        if refunded:
            pauses = DestinationPause.objects.using(owned.db)
            until = now + timedelta(seconds=policy.pause_seconds)
            state, created = pauses.select_for_update().get_or_create(
                destination=destination, defaults={"until": until}
            )
            if not created and state.until <= now:
                state.consecutive += 1
                state.until = until
                state.save(using=owned.db)
            if state.consecutive >= 3:
                logging.getLogger("ledgerroom.delivery").warning(
                    "Destination %s paused %d consecutive times",
                    destination,
                    state.consecutive,
                )
            stats["paused"] = 1


def _portable(rows, policy, destination, size):
    if _paused(rows.db, destination):
        return None
    items = []
    exclude = []
    for _ in range(size):
        item = _conditional_claim(rows, policy, exclude)
        if item is not None and item != "dead":
            exclude.append(item.pk)
        if item is None:
            break
        items.append(item)
    return items


def deliver(
    store, send, limit, archiving, policy, stopped=None, *, batch_size=None, prefetch=1
):
    from . import pg_worker
    from django.db.models.signals import pre_delete, post_delete

    if not transaction.get_autocommit(store.using) or (
        archiving and not settings.USE_TZ
    ):
        raise RuntimeError("Run outside transactions and enable USE_TZ for archives")
    if type(limit) != int or limit < 0 or not callable(send):
        raise ValueError("Expected a nonnegative limit and callable destination")
    stats = dict(delivered=0, retried=0, dead=0, lost=0)
    destination = "archive" if archiving else "send"
    extra = outage_types()
    rows = queue(store.using, destination)
    pg = connections[store.using].vendor == "postgresql" and policy is not None
    fast_ack = (
        pg
        and not archiving
        and not any(
            s.has_listeners(m)
            for s in (pre_delete, post_delete)
            for m in (rows.model, DestinationPause)
        )
    )
    while limit:
        if stopped and stopped():
            break
        started = timezone.now()
        size = min(limit, batch_size or prefetch)
        claimed = (
            pg_worker.claim(rows, policy, destination, size, started, configured_mode())
            if pg
            else _portable(rows, policy, destination, size)
        )
        if claimed is None:
            if policy is None:
                raise DestinationUnavailable("Destination is paused")
            stats["paused"] = 1
            break
        if not claimed:
            break
        limit -= len(claimed)
        items = [x for x in claimed if x != "dead"]
        stats["dead"] += len(claimed) - len(items)
        if not items:
            continue

        if prefetch > 1:
            successes, halt = _individual(
                rows, items, policy, send, stats, started, stopped, extra
            )
            if successes:
                _ack(rows, successes, started, stats, fast_ack, None)
            if halt:
                break
            continue
        try:
            events = tuple(i.record.event() for i in items)
            result = send(events if batch_size else events[0])
            if archiving:
                receipt = asdict(result)
        except Exception as exc:
            now = timezone.now()
            if policy and _unavailable(exc, archiving, extra):
                _outage(
                    _owned(rows, items), policy, destination, stats, now, len(items)
                )
                break
            with transaction.atomic(using=store.using):
                _failed(rows, items, policy, archiving, stats, now)
            if not policy:
                raise
            continue
        _ack(rows, items, started, stats, fast_ack, receipt if archiving else None)
    return stats


def _owned(rows, items):
    if not items:
        raise ValueError("Expected nonempty lease set")
    return rows.filter(
        Q.create([Q(pk=i.pk, lease=i.lease) for i in items], connector=Q.OR)
    )


def _ack(rows, items, started, stats, fast_ack, receipt):
    from . import pg_worker

    if fast_ack:
        deleted = pg_worker.ack(rows, items, started)
    else:
        with transaction.atomic(using=rows.db):
            deleted, _ = _owned(rows, items).delete()
            if deleted:
                if receipt is not None:
                    ArchiveReceipt.objects.using(rows.db).create(
                        record_id=items[0].pk, **receipt
                    )
                DestinationPause.objects.using(rows.db).filter(
                    destination="archive" if receipt is not None else "send",
                    until__lte=started,
                ).delete()
    stats["lost"] += len(items) - deleted
    stats["delivered"] += deleted


def _release(rows, items, stats):
    if items:
        released = _owned(rows, items).update(
            lease=None, available_at=None, attempts=F("attempts") - 1
        )
        stats["lost"] += len(items) - released


def _individual(rows, items, policy, send, stats, started, stopped, extra):
    """Independent callbacks on leased heads. Only successes share an ack."""
    deadline = started + timedelta(seconds=policy.lease_seconds)
    successes = []
    for i, item in enumerate(items):
        if (stopped and stopped()) or timezone.now() >= deadline:
            _release(rows, items[i:], stats)
            return successes, True
        try:
            send(item.record.event())
        except Exception as exc:
            now = timezone.now()
            if _unavailable(exc, False, extra):
                _outage(
                    _owned(rows, items[i:]), policy, "send", stats, now, len(items) - i
                )
                return successes, True
            _failed(rows, [item], policy, False, stats, now)
        except BaseException:
            # The interrupted callback may have committed. Keep its lease.
            _release(rows, items[i + 1 :], stats)
            raise
        else:
            successes.append(item)
    return successes, False


def metrics(using="default", destination=None):
    rows = queue(using, destination)
    now = timezone.now()
    pauses = DestinationPause.objects.using(using)
    if destination:
        pauses = pauses.filter(destination=destination)
    return dict(
        consecutive_pauses=dict(pauses.values_list("destination", "consecutive")),
        paused=_paused(using, destination)
        if destination
        else any(_paused(using, d) for d in ("send", "archive")),
        total=rows.count(),
        ready=_ready(rows, now).count(),
        dead=rows.filter(dead_at__isnull=False).count(),
        leased=rows.filter(lease__isnull=False, available_at__gt=now).count(),
        expired=rows.filter(lease__isnull=False, available_at__lte=now).count(),
        delayed=rows.filter(lease=None, available_at__gt=now).count(),
    )


def redrive(record, using="default", destination=None):
    return (
        queue(using, destination)
        .filter(pk=record, dead_at__isnull=False)
        .update(dead_at=None, attempts=0, available_at=None, lease=None)
    )
