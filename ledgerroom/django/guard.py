"""Optional PostgreSQL guard for the event table."""

from django.db import connections, transaction

_BODY = "BEGIN RAISE EXCEPTION 'ledgerroom: stored events are append-only' USING ERRCODE='0A000'; END"
_TRIGGERS = {
    "ledgerroom_record_no_change": ("UPDATE OR DELETE", "ROW", 1 | 2 | 8 | 16),
    "ledgerroom_record_no_truncate": ("TRUNCATE", "STATEMENT", 2 | 32),
}


def status(using="default"):
    db = connections[using]
    info = dict(
        vendor=db.vendor, installed=False, role_restricted=False, table_owner=None
    )
    if db.vendor != "postgresql":
        return info
    with db.cursor() as c:
        c.execute("""SELECT pg_has_role(t.relowner,'USAGE'),
            has_table_privilege(t.oid,'UPDATE,DELETE,TRUNCATE,TRIGGER')
            OR has_any_column_privilege(t.oid,'UPDATE')
            FROM pg_class t WHERE t.oid=to_regclass('ledgerroom_record')""")
        row = c.fetchone()
        if not row:
            return info
        owner, mutable = row
        info.update(table_owner=owner, role_restricted=not (owner or mutable))
        c.execute(
            """SELECT g.tgname,g.tgtype FROM pg_trigger g
            JOIN pg_proc p ON p.oid=g.tgfoid
            JOIN pg_class t ON t.oid=g.tgrelid
            JOIN pg_language l ON l.oid=p.prolang
            WHERE t.oid='ledgerroom_record'::regclass
            AND g.tgenabled IN ('O','A') AND g.tgqual IS NULL
            AND g.tgattr=''::int2vector AND p.pronamespace=t.relnamespace
            AND p.proname='ledgerroom_reject_change' AND p.prosrc=%s
            AND l.lanname='plpgsql'""",
            [_BODY],
        )
        found = dict(c.fetchall())
        info["installed"] = all(found.get(k) == v[2] for k, v in _TRIGGERS.items())
    return info


def _change(using, enable):
    db = connections[using]
    if db.vendor != "postgresql":
        raise RuntimeError("Append-only guard requires PostgreSQL")
    with transaction.atomic(using=using), db.cursor() as c:
        c.execute("""SELECT quote_ident(n.nspname) FROM pg_class t JOIN pg_namespace n
            ON n.oid=t.relnamespace WHERE t.oid='ledgerroom_record'::regclass""")
        schema = c.fetchone()[0]
        fn = f"{schema}.ledgerroom_reject_change()"
        table = f"{schema}.ledgerroom_record"
        if enable:
            c.execute(
                f"CREATE OR REPLACE FUNCTION {fn} RETURNS trigger LANGUAGE plpgsql AS $$"
                + _BODY
                + "$$"
            )
        for name, (action, scope, _) in _TRIGGERS.items():
            c.execute(f"DROP TRIGGER IF EXISTS {name} ON {table}")
            if enable:
                c.execute(
                    f"CREATE TRIGGER {name} BEFORE {action} ON {table} FOR EACH {scope} EXECUTE FUNCTION {fn}"
                )
        if not enable:
            c.execute(f"DROP FUNCTION IF EXISTS {fn}")


def install(using="default"):
    _change(using, True)


def remove(using="default"):
    _change(using, False)
