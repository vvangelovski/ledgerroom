"""Compare PostgreSQL scheduling index layout on an isolated queue clone."""

import json
import os
import subprocess
import time
from django.conf import settings
import django


def main():
    engine = os.getenv("LEDGER_CONTAINER_ENGINE", "podman")

    def run(*args):
        return subprocess.check_output([engine, *args], text=True).strip()

    box = run(
        "run",
        "--rm",
        "-d",
        "-p",
        "127.0.0.1::5432",
        "-e",
        "POSTGRES_PASSWORD=disposable",
        "docker.io/library/postgres:16-alpine",
    )
    try:
        for _ in range(60):
            if (
                subprocess.call(
                    [
                        engine,
                        "exec",
                        box,
                        "pg_isready",
                        "-h",
                        "127.0.0.1",
                        "-U",
                        "postgres",
                    ],
                    stdout=subprocess.DEVNULL,
                )
                == 0
            ):
                break
            time.sleep(1)
        else:
            raise TimeoutError
        settings.configure(
            SECRET_KEY="local",
            INSTALLED_APPS=["ledgerroom.django"],
            DATABASES={
                "default": dict(
                    ENGINE="django.db.backends.postgresql",
                    NAME="postgres",
                    USER="postgres",
                    PASSWORD="disposable",
                    HOST="127.0.0.1",
                    PORT=run("port", box, "5432/tcp").split(":")[-1],
                )
            },
        )
        django.setup()
        from django.core.management import call_command
        from django.db import connection

        call_command("migrate", verbosity=0)
        with connection.cursor() as cur:
            for n in map(int, os.getenv("INDEX_ROWS", "100000,1000000").split(",")):
                for pct in (0, 1, 100):
                    measure(cur, n, pct)
    finally:
        run("stop", box)


def measure(cur, n, pct):
    cur.execute("CREATE TEMP TABLE q (LIKE ledgerroom_pending INCLUDING INDEXES)")
    cur.execute("""SELECT indexrelid::regclass::text, pg_get_expr(indpred,indrelid)
    FROM pg_index WHERE indrelid='q'::regclass AND NOT indisprimary""")
    ((index, condition),) = cur.fetchall()
    assert condition == "(available_at IS NOT NULL)"
    cur.execute(
        """INSERT INTO q(record_id,attempts,archive_only,archive_failures,available_at)
        SELECT g,0,false,0,CASE WHEN g%%100 < %s THEN now()+g*interval '1 second' END
        FROM generate_series(1,%s) g""",
        [pct, n],
    )
    cur.execute("CREATE INDEX full_schedule ON q(available_at)")
    # Rebuild both from identical rows to eliminate insertion-order bias.
    from psycopg import sql

    cur.execute(sql.SQL("REINDEX INDEX {}").format(sql.Identifier(index)))
    cur.execute(
        """SELECT pg_relation_size(%s),pg_relation_size('full_schedule'),
                 pg_total_relation_size('q'), count(available_at) FROM q""",
        [index],
    )
    sparse, full, total, due = cur.fetchone()
    assert due == n * pct // 100
    print(
        json.dumps(
            dict(
                rows=n,
                scheduled_pct=pct,
                partial=sparse,
                full=full,
                queue_before=total - sparse,
                queue_after=total - full,
            )
        )
    )
    cur.execute("DROP TABLE q")


if __name__ == "__main__":
    main()
