import json
from contextlib import contextmanager
import signal
import threading
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils.module_loading import import_string
from ledgerroom.django.delivery import metrics, redrive, RetryPolicy, queue
from ledgerroom.django.store import DjangoStore


@contextmanager
def _shutdown():
    stop = threading.Event()
    if threading.current_thread() != threading.main_thread():
        yield stop.is_set
        return
    previous = signal.signal(signal.SIGTERM, lambda *_: stop.set())
    try:
        yield stop.is_set
    finally:
        signal.signal(signal.SIGTERM, previous)


class Command(BaseCommand):
    help = "Inspect the queue, retry dead letters or run one bounded worker batch."

    def add_arguments(self, parser):
        parser.add_argument("action", choices=["stats", "dead", "redrive", "work"])
        parser.add_argument("--destination", choices=["archive", "send"])
        parser.add_argument("--database", default="default")
        parser.add_argument("--record", type=int, action="append")
        parser.add_argument("--loop", action="store_true")
        parser.add_argument(
            "--adaptive",
            action="store_true",
            help="Back off from 250 ms to the configured idle limit after empty polls",
        )
        parser.add_argument("--idle-seconds", type=int)
        parser.add_argument(
            "--prefetch",
            type=int,
            help="Lease 1–128 heads for individual sender callbacks",
        )
        parser.add_argument("--limit", type=int)
        parser.add_argument(
            "--batch-size",
            type=int,
            help="Use LEDGERROOM_SEND_BATCH for 1–128 independent stream heads",
        )
        parser.add_argument("--apply", action="store_true")

    def handle(self, action, database, record, limit, apply, **options):
        if action != "redrive" and (record is not None or apply):
            raise CommandError("Only redrive accepts --record and --apply")
        if action != "work" and limit is not None:
            raise CommandError("Only work accepts --limit")
        size = options["batch_size"]
        prefetch = options["prefetch"]
        if prefetch is not None and (
            action != "work"
            or size is not None
            or options["destination"] == "archive"
            or not 1 <= prefetch <= 128
        ):
            raise CommandError(
                "Use --prefetch 1 to 128 for individual sender work only"
            )
        if size is not None and (
            action != "work"
            or not 1 <= size <= 128
            or options["destination"] == "archive"
        ):
            raise CommandError("Use --batch-size 1 to 128 for sender work only")
        if options["adaptive"] and (action != "work" or not options["loop"]):
            raise CommandError("Use --adaptive with work --loop")
        idle = options["idle_seconds"]
        if options["loop"] and action != "work":
            raise CommandError("Only work accepts --loop")
        if idle is not None and (not options["loop"] or idle < 1):
            raise CommandError("Use positive --idle-seconds with --loop")
        store = DjangoStore(database)
        destination = options["destination"]
        dual = getattr(settings, "LEDGERROOM_DUAL_OUTBOX", False)
        if dual and not destination:
            raise CommandError("Specify --destination archive or send")
        if not dual and destination:
            raise CommandError("Enable dual delivery before selecting a destination")
        rows = queue(database, destination)
        if action == "stats":
            result = metrics(database, destination)
        elif action == "dead":
            for item in rows.filter(dead_at__isnull=False).order_by("pk").iterator():
                self.stdout.write(
                    json.dumps(
                        dict(
                            record=item.pk,
                            attempts=item.attempts,
                            dead_at=item.dead_at.isoformat(),
                        )
                    )
                )
            return
        elif action == "redrive":
            if not record:
                raise CommandError("Supply --record")
            from django.db import transaction

            ids = sorted(set(record if isinstance(record, list) else [record]))
            with transaction.atomic(using=database):
                for pk in ids:
                    found = (
                        redrive(pk, database, destination)
                        if apply
                        else rows.filter(pk=pk, dead_at__isnull=False).exists()
                    )
                    if not found:
                        raise CommandError("Expected only dead letters")
            result = dict(status="queued" if apply else "eligible")
            if len(ids) == 1:
                result["record"] = ids[0]
            else:
                result["records"] = ids
        else:
            factory = getattr(settings, "LEDGERROOM_ARCHIVE_FACTORY", None)
            send = getattr(
                settings, "LEDGERROOM_SEND_BATCH" if size else "LEDGERROOM_SEND", None
            )
            if size and send is None:
                raise CommandError(
                    "Configure LEDGERROOM_SEND_BATCH before using --batch-size"
                )
            if dual:
                if destination == "archive":
                    send = None
                else:
                    factory = None
            if prefetch and factory:
                raise CommandError("Prefetch requires a sender")
            if bool(factory) == bool(send):
                raise CommandError("Configure exactly one destination")
            if limit is not None and limit < 1:
                raise CommandError("Use a positive limit")
            if isinstance(factory, str):
                factory = import_string(factory)
            if isinstance(send, str):
                send = import_string(send)
            policy = RetryPolicy(**getattr(settings, "LEDGERROOM_RETRY", {}))
            with _shutdown() as stopped:
                batch = dict(
                    stopped=stopped,
                    send=send,
                    archive=factory() if factory else None,
                    policy=policy,
                    limit=limit or 100,
                )
                if prefetch:
                    batch["prefetch"] = prefetch
                if size:
                    batch.pop("archive")
                    batch["size"] = size
                if options["loop"]:
                    from ledgerroom.django.worker import run_loop

                    return run_loop(
                        store,
                        idle_seconds=idle or 30,
                        adaptive=options["adaptive"],
                        report=lambda r: self.stdout.write(
                            json.dumps(r, sort_keys=True)
                        ),
                        **batch,
                    )
                result = (store.work_batch if size else store.work)(**batch)
        self.stdout.write(json.dumps(result, sort_keys=True))
