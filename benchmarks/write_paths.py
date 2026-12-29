"""Disposable PostgreSQL append comparison using the real statement and events."""

from lab import db, connection, Event, emit, latency
from django.db import transaction
from time import perf_counter
from contextlib import nullcontext


def variant(execute, sql, params, many, context):
    if not sql.startswith("WITH mode"):
        return execute(sql, params, many, context)
    if strategy == "function":
        return execute(
            "SELECT * FROM pg_temp.append_trial("
            + ",".join(["%s"] * len(params))
            + ")",
            params,
            many,
            context,
        )
    if strategy == "max":
        # Benchmark only. On a corrupted prefix this has different semantics.
        sql = (
            sql.replace("OR EXISTS (", "OR (")
            .replace(
                "SELECT 1 FROM ledgerroom_record",
                "SELECT max(revision) FROM ledgerroom_record",
            )
            .replace("stream = %s AND revision = %s", "stream = %s")
        )
        sql = sql.replace(
            "stream = %s\n                ))", "stream = %s\n                ) = %s)"
        )
        assert "max(revision)" in sql and sql.count("%s") == len(params)
    return execute(sql, params, many, context)


def capture(execute, sql, params, many, context):
    if sql.startswith("WITH mode"):
        statements.append(sql)
    return execute(sql, params, many, context)


statements = []
db.append(Event("base", "s", 1, "1", "k", "{}"))
with transaction.atomic(), connection.execute_wrapper(capture):
    db.append_in_transaction(Event("base", "s", 2, "2", "k", "{}"))
parts = statements[0].split("%s")
assert len(parts) == 13
body = parts[0] + "".join(f"${i}{part}" for i, part in enumerate(parts[1:], 1))
with connection.cursor() as c:
    c.execute(f"""CREATE FUNCTION pg_temp.append_trial(text,text,bigint,text,text,text,boolean,bigint,text,text,bigint,boolean)
    RETURNS TABLE(a boolean,b bigint,c bigint,d bigint) LANGUAGE sql AS $$ {body} $$""")

for trial in range(11):
    choices = ["direct", "function", "max"]
    offset = trial % 3
    for strategy in choices[offset:] + choices[:offset]:
        times = []
        tenant = f"{trial}-{strategy}"
        db.append(Event(tenant, "s", 1, "1", "k", "{}"))
        with (
            transaction.atomic(),
            (
                connection.execute_wrapper(variant)
                if strategy != "direct"
                else nullcontext()
            ),
        ):
            for i in range(2, 202):
                e = Event(tenant, "s", i, str(i), "k", "{}")
                start = perf_counter()
                db.append_in_transaction(e)
                times.append(1000 * (perf_counter() - start))
        assert db.projection_head(tenant, "s") == 201
        emit(trial=trial + 1, strategy=strategy, **latency(times))
