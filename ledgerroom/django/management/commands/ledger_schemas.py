"""Check a candidate registry against local history before deployment."""

import json
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils.module_loading import import_string
from ledgerroom.django.models import Record


class Command(BaseCommand):
    help = "Read local events with LEDGERROOM_SCHEMAS. Exit nonzero on incompatible history."

    def add_arguments(self, parser):
        parser.add_argument("--database", default="default")

    def handle(self, database, **options):
        registry = getattr(settings, "LEDGERROOM_SCHEMAS", None)
        if isinstance(registry, str):
            registry = import_string(registry)
        if not callable(getattr(registry, "decode", None)):
            raise CommandError("Configure LEDGERROOM_SCHEMAS with a Registry")
        checked = failed = 0
        rows = Record.objects.using(database).order_by("pk")
        last = None
        while True:
            page = list((rows if last is None else rows.filter(pk__gt=last))[:500])
            if not page:
                break
            for row in page:
                checked += 1
                try:
                    registry.decode(row.event())
                except (ValueError, TypeError):
                    failed += 1
                    self.stdout.write(
                        json.dumps(dict(record=row.pk, status="incompatible"))
                    )
            last = page[-1].pk
        self.stdout.write(json.dumps(dict(checked=checked, failed=failed)))
        if failed:
            raise CommandError("Incompatible event history")
