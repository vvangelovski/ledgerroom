"""Isolated PostgreSQL layout, projection and logical-backup experiment."""

import hashlib
import json
import tempfile
from time import perf_counter
from django.db import connection


def project(db, mode, table):
    # Read only the columns needed to reconstruct the action counts and order.
    col = {"es": "state", "ledger": "body"}.get(mode, "action")
    counts = {}
    digest = hashlib.sha256()
    with db.cursor(name="projection") as cur:
        cur.itersize = 4096
        cur.execute(f"SELECT {col} FROM {table} ORDER BY id")
        for (value,) in cur:
            action = json.loads(value)["action"] if mode in ("ledger", "es") else value
            counts[action] = counts.get(action, 0) + 1
            digest.update(action.encode() + b"\n")
    return counts, digest.hexdigest()


def restore(cur, file, digest):
    file.seek(0)
    if hashlib.file_digest(file, "sha256").digest() != digest:
        raise ValueError("archive mismatch")
    file.seek(0)
    with cur.copy("COPY restored FROM STDIN (FORMAT BINARY)") as copy:
        while block := file.read(1024 * 1024):
            copy.write(block)


def measure(model, mode, app, expected, sizes):
    db = connection.connection
    source = connection.ops.quote_name(model._meta.db_table)
    fields = [field.column for field in model._meta.local_fields]
    names = [connection.ops.quote_name(f) for f in fields]
    expr = []
    for field, name in zip(fields, names, strict=True):
        if field in {"id", "revision", "originator_version", "history_id", "pgh_id"}:
            expr.append("g")
        elif field == "event_id":
            expr.append("'event/' || g")
        else:
            expr.append("s." + name)
    previous = 0
    with db.cursor() as cur:
        cur.execute(f"CREATE TABLE fixture (LIKE {source} INCLUDING INDEXES)")
        cur.execute(
            f"CREATE TEMP TABLE sample AS SELECT *, row_number() OVER (ORDER BY id) AS seq FROM {source}"
        )
        cur.execute("SELECT count(*) FROM sample")
        assert cur.fetchone()[0] == len(expected)
        for n in sizes:
            assert previous < n
            cur.execute(
                f"""INSERT INTO fixture ({",".join(names)})
            SELECT {",".join(expr)} FROM generate_series(%s,%s) g
            JOIN sample s ON s.seq=1+mod(g-1,%s) ORDER BY g""",
                (previous + 1, n, len(expected)),
            )
            previous = n
            cur.execute("ANALYZE fixture")
            cur.execute("SELECT pg_total_relation_size('fixture')")
            size = cur.fetchone()[0]
            start = perf_counter()
            with db.transaction():
                counts, signature = project(db, mode, "fixture")
            replay = perf_counter() - start
            cycle = "".join(x + "\n" for x in expected).encode()
            check = hashlib.sha256()
            for _ in range(n // len(expected)):
                check.update(cycle)
            for x in expected[: n % len(expected)]:
                check.update(x.encode() + b"\n")
            assert signature == check.hexdigest() and sum(counts.values()) == n
            with tempfile.TemporaryFile() as file:
                start = perf_counter()
                digest = hashlib.sha256()
                with cur.copy(
                    "COPY (SELECT * FROM fixture ORDER BY id) TO STDOUT (FORMAT BINARY)"
                ) as out:
                    for block in out:
                        digest.update(block)
                        file.write(block)
                archive_bytes = file.tell()
                export = perf_counter() - start
                cur.execute("CREATE TABLE restored (LIKE fixture INCLUDING INDEXES)")
                try:
                    restore(cur, file, b"bad")
                except ValueError:
                    pass
                else:
                    raise AssertionError("bad checkpoint accepted")
                start = perf_counter()
                restore(cur, file, digest.digest())
                elapsed = perf_counter() - start
                recovered = hashlib.sha256()
                with cur.copy(
                    "COPY (SELECT * FROM restored ORDER BY id) TO STDOUT (FORMAT BINARY)"
                ) as out:
                    for block in out:
                        recovered.update(block)
                assert recovered.digest() == digest.digest()
                cur.execute("DROP TABLE restored")
            print(
                json.dumps(
                    dict(
                        app=app,
                        mode=mode,
                        rows=n,
                        storage=size,
                        replay_s=replay,
                        export_s=export,
                        archive_bytes=archive_bytes,
                        restore_s=elapsed,
                        verified=True,
                    )
                ),
                flush=True,
            )
