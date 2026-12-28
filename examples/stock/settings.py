SECRET_KEY = "disposable-stock-example"
INSTALLED_APPS = ["ledgerroom.django", "examples.stock"]
DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
