"""Read-only, database-wide queue and optional stream diagnostics."""

import json
from django.core.management.base import BaseCommand, CommandError
from ledgerroom.django.delivery import metrics, check_mode
from ledgerroom.django.store import DjangoStore
from ledgerroom.streams import iter_events


class Command(BaseCommand):
    help = "Emit JSON and fail on queue incidents or an unreadable stream."

    def add_arguments(self, parser):
        parser.add_argument("--database", default="default")
        parser.add_argument("--tenant")
        parser.add_argument("--stream")
        parser.add_argument("--max-pending", type=int)

    def handle(self, database, tenant, stream, max_pending, **options):
        if (tenant is None) != (stream is None) or (
            max_pending is not None and max_pending < 0
        ):
            raise CommandError("Pair tenant and stream and use a nonnegative threshold")
        result = {"version": 1, "queues": {}, "issues": []}
        issues = result["issues"]
        try:
            destinations = ("archive", "send") if check_mode(database) else (None,)
            for dest in destinations:
                name = dest or "combined"
                values = metrics(database, dest)
                result["queues"][name] = values
                for field in ("dead", "expired", "paused"):
                    if values[field]:
                        issues.append(f"{name}.{field}")
                if max_pending is not None and values["total"] > max_pending:
                    issues.append(f"{name}.backlog")
        except (RuntimeError, ValueError):
            issues.append("queue.configuration")
        if stream is not None:
            from ledgerroom import Conflict

            try:
                result["checked"] = sum(
                    1 for _ in iter_events(DjangoStore(database), tenant, stream)
                )
            except (ValueError, Conflict):
                issues.append("stream.invalid")
        self.stdout.write(json.dumps(result, sort_keys=True))
        if issues:
            raise CommandError("Ledgerroom needs attention")
