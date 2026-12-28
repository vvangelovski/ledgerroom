from django.apps import AppConfig


class LedgerConfig(AppConfig):
    name = "ledgerroom.django"
    label = "ledgerroom"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self):
        from django.core.checks import register

        register(check_settings)


def check_settings(app_configs=None, **kwargs):
    from django.conf import settings
    from django.core.checks import Error
    from django.utils.module_loading import import_string
    from .delivery import RetryPolicy

    errors = []
    dual = getattr(settings, "LEDGERROOM_DUAL_OUTBOX", False)
    if type(dual) != bool:
        errors.append(
            Error("LEDGERROOM_DUAL_OUTBOX must be boolean", id="ledgerroom.E001")
        )
    try:
        RetryPolicy(**getattr(settings, "LEDGERROOM_RETRY", {}))
    except (TypeError, ValueError):
        errors.append(Error("Invalid LEDGERROOM_RETRY", id="ledgerroom.E002"))
    for key in ("LEDGERROOM_SEND", "LEDGERROOM_ARCHIVE_FACTORY", "LEDGERROOM_SCHEMAS"):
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
    return errors
