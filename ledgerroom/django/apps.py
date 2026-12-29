from django.apps import AppConfig


class LedgerConfig(AppConfig):
    name = "ledgerroom.django"
    label = "ledgerroom"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self):
        from django.core.checks import register

        register(check_settings)
        register("database")(check_identifiers)


def check_settings(app_configs=None, **kwargs):
    from django.conf import settings
    from django.core.checks import Error
    from django.utils.module_loading import import_string
    from .delivery import RetryPolicy, outage_types

    errors = []
    for key, code in [
        ("LEDGERROOM_REQUIRE_GUARD", "E006"),
        ("LEDGERROOM_NOTIFY", "E007"),
    ]:
        if type(getattr(settings, key, False)) is not bool:
            errors.append(Error(f"{key} must be boolean", id=f"ledgerroom.{code}"))
    dual = getattr(settings, "LEDGERROOM_DUAL_OUTBOX", False)
    if type(dual) != bool:
        errors.append(
            Error("LEDGERROOM_DUAL_OUTBOX must be boolean", id="ledgerroom.E001")
        )
    try:
        RetryPolicy(**getattr(settings, "LEDGERROOM_RETRY", {}))
    except (TypeError, ValueError):
        errors.append(Error("Invalid LEDGERROOM_RETRY", id="ledgerroom.E002"))
    for key in (
        "LEDGERROOM_SEND",
        "LEDGERROOM_SEND_BATCH",
        "LEDGERROOM_ARCHIVE_FACTORY",
        "LEDGERROOM_SCHEMAS",
    ):
        value = getattr(settings, key, None)
        if value is None:
            continue
        try:
            if isinstance(value, str):
                value = import_string(value)
            if key == "LEDGERROOM_SCHEMAS":
                value = getattr(value, "decode", None)
            if not callable(value):
                raise TypeError
        except (ImportError, TypeError):
            errors.append(Error(f"Invalid {key}", id="ledgerroom.E003"))
    try:
        outage_types()
    except (TypeError, ValueError, ImportError):
        errors.append(
            Error("Invalid LEDGERROOM_OUTAGE_EXCEPTIONS", id="ledgerroom.E004")
        )
    return errors


def check_identifiers(app_configs=None, databases=None, **kwargs):
    from django.db import connections
    from django.core.checks import Error
    from .models import Record

    errors = []
    for alias in databases or ():
        db = connections[alias]
        from django.conf import settings
        from .guard import status

        if (
            db.vendor == "postgresql"
            and getattr(settings, "LEDGERROOM_REQUIRE_GUARD", False)
            and not status(alias)["installed"]
        ):
            errors.append(
                Error(
                    f"Missing or invalid Ledgerroom guard on {alias}",
                    id="ledgerroom.E006",
                )
            )
        if db.vendor != "mysql":
            continue
        table = Record._meta.db_table
        with db.cursor() as cursor:
            cursor.execute(
                "SELECT COLUMN_NAME,COLLATION_NAME FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME=%s",
                [table],
            )
            columns = dict(cursor.fetchall())
        if columns and any(
            columns.get(k) != "utf8mb4_0900_bin"
            for k in ("tenant", "stream", "event_id", "kind")
        ):
            errors.append(
                Error(
                    f"Unsafe Ledgerroom identifier collation on {alias}",
                    hint="Check migration 0005 and repair identifier columns before allowing access.",
                    id="ledgerroom.E005",
                )
            )
    return errors
