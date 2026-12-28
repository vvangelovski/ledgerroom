import json
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils.module_loading import import_string


class Command(BaseCommand):
    help = "Create, verify or restore an archive checkpoint."

    def add_arguments(self, parser):
        parser.add_argument("action", choices=["create", "restore", "verify"])
        parser.add_argument("--database", default="default")
        parser.add_argument("--digest")
        parser.add_argument("--object-version")
        parser.add_argument("--base-digest")
        parser.add_argument("--base-version")
        parser.add_argument("--apply", action="store_true")

    def handle(self, action, database, digest, object_version, apply, **options):
        base = None
        if options["base_digest"] or options["base_version"]:
            if action != "create" or not (
                options["base_digest"] and options["base_version"]
            ):
                raise CommandError(
                    "Use --base-digest and --base-version together on create"
                )
            base = dict(digest=options["base_digest"], version=options["base_version"])
        factory = getattr(settings, "LEDGERROOM_ARCHIVE_FACTORY", None)
        if not factory or not settings.USE_TZ:
            raise CommandError("Configure LEDGERROOM_ARCHIVE_FACTORY and USE_TZ")
        if action == "create" and (digest or object_version or apply):
            raise CommandError("Unexpected restore options")
        if action == "verify" and apply:
            raise CommandError("Verification is read-only")
        if action != "create" and (not digest or not object_version):
            raise CommandError("Supply --digest and --object-version")
        try:
            from ledgerroom.django.recovery import checkpoint, restore, verify_local

            archive = (
                import_string(factory) if isinstance(factory, str) else factory
            )()
            if action == "create":
                result = checkpoint(archive, database, base=base)
            elif action == "verify":
                result = verify_local(archive, digest, object_version, using=database)
            else:
                count = restore(
                    archive, digest, object_version, using=database, apply=apply
                )
                result = dict(
                    count=count, status="restored" if apply else "verified_dry_run"
                )
        except Exception as error:
            raise CommandError(
                f"Checkpoint {action} failed ({type(error).__name__})"
            ) from error
        self.stdout.write(json.dumps(result))
