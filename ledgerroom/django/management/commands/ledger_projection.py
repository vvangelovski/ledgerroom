import json
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils.module_loading import import_string
from ledgerroom.projections import Projection, StaleSnapshot
from ledgerroom.django.projections import DjangoSnapshots, inspect_projection
from ledgerroom.django.store import DjangoStore


class Command(BaseCommand):
    help = "Inspect, verify or rebuild one configured stream projection."

    def add_arguments(self, parser):
        parser.add_argument("action", choices=["inspect", "verify", "rebuild"])
        parser.add_argument("name")
        parser.add_argument("--tenant", required=True)
        parser.add_argument("--stream", required=True)
        parser.add_argument("--database", default="default")
        parser.add_argument("--batch", default=500, type=int)
        parser.add_argument("--generation")
        parser.add_argument("--apply", action="store_true")

    def handle(self, action, name, tenant, stream, database, batch, apply, **options):
        definition = getattr(settings, "LEDGERROOM_PROJECTIONS", {}).get(name)
        if isinstance(definition, str):
            definition = import_string(definition)
        if not isinstance(definition, Projection):
            raise CommandError("Unknown projection")
        if batch < 1 or (apply and action != "rebuild"):
            raise CommandError("Use a positive batch and --apply only for rebuild")
        generation = options.get("generation")
        if generation is not None and not (action == "rebuild" and apply):
            raise CommandError("A generation requires rebuild --apply")
        try:
            if generation is not None:
                from ledgerroom.django.projections import resume_rebuild

                resume_rebuild(
                    definition,
                    tenant,
                    stream,
                    generation=generation,
                    using=database,
                    batch=batch,
                )
            elif action == "rebuild" and apply:
                definition.run(
                    DjangoStore(database),
                    tenant,
                    stream,
                    snapshots=DjangoSnapshots(database),
                    batch=batch,
                    rebuild=True,
                )
            report = inspect_projection(
                definition,
                tenant,
                stream,
                using=database,
                verify=action == "verify" or apply,
                batch=batch,
            )
        except (ValueError, StaleSnapshot) as exc:
            raise CommandError(
                "Cannot replay this stream. Check the definition and source history."
            ) from exc
        if action == "rebuild":
            report["applied"] = apply
        output = json.dumps(report)
        if (action == "verify" or apply) and report["status"] != "verified":
            raise CommandError(output)
        return output
