import json
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from ledgerroom.django.models import OutboxMode, Pending, SendPending


class Command(BaseCommand):
    help = (
        "Inspect persisted delivery mode. Stop all writers and workers before --apply."
    )

    def add_arguments(self, parser):
        parser.add_argument("--database", default="default")
        parser.add_argument("--apply", action="store_true")

    def handle(self, database, apply, **options):
        configured = getattr(settings, "LEDGERROOM_DUAL_OUTBOX", False)
        if type(configured) != bool:
            raise CommandError("Expected a boolean mode")
        with transaction.atomic(using=database):
            modes = OutboxMode.objects.using(database)
            mode = modes.select_for_update().filter(pk=1).first()
            busy = any(
                m.objects.using(database).exists() for m in (Pending, SendPending)
            )
            if apply:
                if busy:
                    raise CommandError("Drain both queues before applying mode")
                mode, _ = modes.update_or_create(pk=1, defaults={"dual": configured})
            self.stdout.write(
                json.dumps(
                    dict(
                        configured_dual=configured,
                        stored_dual=mode.dual if mode else None,
                        pending=busy,
                    )
                )
            )
