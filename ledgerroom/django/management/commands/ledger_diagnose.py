"""Database-wide diagnostics without exposing payloads or issuing writes."""

import json
from django.core.management.base import BaseCommand, CommandError
from django.db import connections
from ledgerroom.django.models import Pending, SendPending, Record
from ledgerroom.django.delivery import check_mode, metrics


def relation_stats(connection, model):
    with connection.cursor() as cursor:
        cursor.execute(
            """SELECT pg_total_relation_size(relid),pg_indexes_size(relid),
            n_live_tup,n_dead_tup,n_tup_upd,n_tup_hot_upd,
            last_autovacuum,last_autoanalyze FROM pg_stat_user_tables
            WHERE relid=%s::regclass""",
            [model._meta.db_table],
        )
        row = cursor.fetchone()
    if row is None:
        return None
    keys = (
        "total_bytes",
        "index_bytes",
        "estimated_live",
        "estimated_dead",
        "updates",
        "hot_updates",
        "last_autovacuum",
        "last_autoanalyze",
    )
    return dict(zip(keys, row, strict=True))


class Command(BaseCommand):
    help = "Report event count, queue state and PostgreSQL relation statistics as JSON."

    def add_arguments(self, parser):
        parser.add_argument("--database", default="default")

    def handle(self, database, **options):
        db = connections[database]
        queues = {}
        advice = []
        try:
            dual = check_mode(database)
            for destination in ("send", "archive") if dual else (None,):
                name = destination or "combined"
                state = metrics(database, destination)
                queues[name] = state
                for key, hint in [
                    ("dead", "Inspect dead letters before redrive"),
                    ("expired", "Compare receiver latency with lease duration"),
                    ("paused", "Check destination availability"),
                ]:
                    if state[key]:
                        advice.append(f"{name}: {hint}")
        except (RuntimeError, ValueError) as exc:
            raise CommandError("Check outbox mode and queue configuration") from exc
        storage = {}
        if db.vendor == "postgresql":
            for model in (Record, Pending, SendPending):
                name = model._meta.db_table
                stats = relation_stats(db, model)
                storage[name] = stats
                if stats and stats["estimated_dead"] > max(
                    1000, stats["estimated_live"]
                ):
                    advice.append(
                        f"{name}: Inspect vacuum activity and dead tuple estimates"
                    )
        self.stdout.write(
            json.dumps(
                dict(
                    version=1,
                    vendor=db.vendor,
                    events=Record.objects.using(database).count(),
                    queues=queues,
                    postgresql=storage,
                    recommendations=advice,
                ),
                sort_keys=True,
                default=str,
            )
        )
