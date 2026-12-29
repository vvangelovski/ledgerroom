import json
from django.core.management.base import BaseCommand, CommandError
from ledgerroom.django import guard


class Command(BaseCommand):
    help = "Inspect or explicitly change PostgreSQL event protection."
    requires_system_checks = []

    def add_arguments(self, parser):
        parser.add_argument("action", choices=["status", "install", "remove"])
        parser.add_argument("--database", default="default")
        parser.add_argument("--apply", action="store_true")

    def handle(self, action, database, apply, **kwargs):
        result = "reported"
        if action != "status":
            result = "dry_run"
            if apply:
                try:
                    getattr(guard, action)(database)
                except RuntimeError as exc:
                    raise CommandError(str(exc)) from exc
                result = "installed" if action == "install" else "removed"
        return json.dumps(dict(guard.status(database), status=result))
