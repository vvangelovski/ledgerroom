# Reporting a vulnerability

Contact the maintainer privately through the contact information on the GitHub profile. Use private vulnerability reporting if enabled. Include the affected revision, backend and a minimal synthetic reproduction. Keep credentials, tenant identifiers and real event data out of reports.

## Security boundaries

Treat builds before migration 0005 as unsafe for MySQL tenant separation. Stop traffic, back up and inspect historical identifiers before migrating. Previously conflated rows cannot be separated automatically. Audit affected deployments for prior cross-tenant access. The change to exact MySQL comparisons is irreversible through Django migrations. Restore a backup if rollback is necessary.

Applications must authorize and scope every read and write. Commands run across all tenants. Database operators can change local history. Restrict modification privileges, separate archive administration from application credentials and retain checkpoint references independently. A checkpoint covers only its recorded prefix.

Do not archive personal data, credentials or secrets. Use opaque references and keep identifying data in a separately managed system. Event bodies and recovery staging files contain plaintext. Protect temporary disks and backups. Locked objects may remain readable throughout retention. There is no built-in erasure mechanism. Examples use synthetic data.

The optional PostgreSQL guard rejects UPDATE, DELETE and TRUNCATE on
events. Owners, privileged roles and administrators can alter or bypass
it. Status checks current effective privileges and trigger definitions,
without auditing possible SET ROLE paths, privileged functions or future
grants. INSERT can still create false events. Keep independently trusted
checkpoint references and storage retention controls. See [role setup](docs/operations.md).
