import os
import secrets
from wsgiref.simple_server import make_server
import django


def main():
    os.environ["DJANGO_SETTINGS_MODULE"] = "examples.history.settings"
    django.setup()
    from django.core.management import call_command
    from django.core.wsgi import get_wsgi_application
    from django.contrib.staticfiles.handlers import StaticFilesHandler
    from .demo import seed

    call_command("migrate", run_syncdb=True, verbosity=0)
    password = secrets.token_urlsafe(16)
    seed(password)
    with make_server(
        "127.0.0.1", 0, StaticFilesHandler(get_wsgi_application())
    ) as server:
        print(f"http://127.0.0.1:{server.server_port}/admin/ledgerroom/record/")
        print(f"operator / {password}")
        server.serve_forever()


if __name__ == "__main__":
    main()
