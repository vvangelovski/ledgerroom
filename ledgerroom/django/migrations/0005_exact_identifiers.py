from django.db import migrations


def exact_identifiers(apps, schema_editor):
    connection = schema_editor.connection
    if connection.vendor != "mysql":
        return
    if connection.mysql_is_mariadb or connection.mysql_version < (8, 0, 17):
        raise RuntimeError("Ledgerroom requires MySQL 8.0.17+ with utf8mb4_0900_bin")
    table = schema_editor.quote_name(
        apps.get_model("ledgerroom", "Record")._meta.db_table
    )
    columns = ", ".join(
        f"MODIFY COLUMN {name} varchar(128) CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_bin NOT NULL"
        for name in ("tenant", "stream", "event_id", "kind")
    )
    schema_editor.execute(f"ALTER TABLE {table} {columns}")


class Migration(migrations.Migration):
    dependencies = [
        ("ledgerroom", "0004_pending_attempts_pending_available_at_and_more")
    ]
    operations = [migrations.RunPython(exact_identifiers, atomic=False)]
