import json
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils.module_loading import import_string
from ledgerroom.django.delivery import metrics, redrive, RetryPolicy
from ledgerroom.django.store import DjangoStore


class Command(BaseCommand):
    help = "Inspect the queue, retry one dead letter or run one bounded worker batch."

    def add_arguments(self, parser):
        parser.add_argument("action", choices=["stats", "dead", "redrive", "work"])
        parser.add_argument("--database", default="default")
        parser.add_argument("--record", type=int)
        parser.add_argument("--limit", type=int)
        parser.add_argument("--apply", action="store_true")

    def handle(self, action, database, record, limit, apply, **options):
        if action != "redrive" and (record is not None or apply):
            raise CommandError("Only redrive accepts --record and --apply")
        if action != "work" and limit is not None:
            raise CommandError("Only work accepts --limit")
        store = DjangoStore(database)
        if action == "stats":
            result = metrics(database)
        elif action == "dead":
            for item in (
                store.pending.filter(dead_at__isnull=False).order_by("pk").iterator()
            ):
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
            if apply:
                found = redrive(record, database)
            else:
                found = store.pending.filter(pk=record, dead_at__isnull=False).exists()
            if not found:
                raise CommandError("Expected a dead letter")
            result = dict(record=record, status="queued" if apply else "eligible")
        else:
            factory = getattr(settings, "LEDGERROOM_ARCHIVE_FACTORY", None)
            send = getattr(settings, "LEDGERROOM_SEND", None)
            if bool(factory) == bool(send):
                raise CommandError("Configure exactly one destination")
            if limit is not None and limit < 1:
                raise CommandError("Use a positive limit")
            if isinstance(factory, str):
                factory = import_string(factory)
            if isinstance(send, str):
                send = import_string(send)
            policy = RetryPolicy(**getattr(settings, "LEDGERROOM_RETRY", {}))
            result = store.work(
                send=send,
                archive=factory() if factory else None,
                policy=policy,
                limit=limit or 100,
            )
        self.stdout.write(json.dumps(result, sort_keys=True))
