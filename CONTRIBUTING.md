# Local verification

Use Python 3.12 in a fresh environment with Git, uv and Ruff. Install dependencies from the checkout.

```sh
python -m pip install uv ruff '.[django,s3]' 'Django~=5.2.0'
sh ci/check.sh
python -m pip install 'psycopg[binary]' 'PyMySQL[rsa]' -r examples/stock/requirements.txt -r examples/history/requirements.txt
sh ci/check.sh full
```

The full suite needs running Podman. It creates disposable PostgreSQL, MySQL and RustFS containers. The wheel check creates an isolated environment and runs migrations outside the checkout. Run before pushing. Record the backend versions and failures. Do not publish from this script.

Hosted Linux runners set LEDGER_CONTAINER_ENGINE=docker. Local checks default to Podman. Both paths use the same disposable database and recovery scripts.

## Upgrade and failure drills

The normal suite migrates populated 0007 tables to the latest schema using Django's migration executor. It checks a dual outbox, expired lease, parked sender, receipt and tenant histories. The PostgreSQL and MySQL example runners exercise this same test. This covers the historical schema, not a rolling deployment of two application versions.

Run the two complete README and SQLite examples with `python ci/docs.py`. It also checks local Markdown file targets.

On POSIX with the Django extra installed, run the scheduled checks locally with Podman and the example dependencies from the full suite.

```sh
python -m pip install hypothesis==6.179.0
python -m ci.resilience
sh examples/history/podman.sh postgresql
sh examples/history/podman.sh mysql
```

The drill generates in-memory histories, kills real SQLite worker processes before and after a local file write, advances lease expiry and closes a socket peer. Redelivery after the write is expected. The Resilience workflow runs these drills twice a week and on demand with Python 3.14 and Django 6.x. The regular full job retains Python 3.12 and Django 5.2.

### Weekly compatibility

Run `sh ci/distribution.sh` with uv to install the source distribution twice, once per optional extra. In a disposable virtual environment with Roomkit's five-project dependencies, `sh ci/downstream.sh ../mailroom ../django-roomkit` replaces the installed Ledgerroom with this checkout and runs both consumers on SQLite. The weekly workflow also runs both consumers on PostgreSQL 16. For a local repeat set LEDGER_TEST_CONSUMERS_PG=1 and PGHOST, PGPORT, PGUSER and PGPASSWORD for a disposable server with test database creation privileges.

Use the consumer revisions in .github/workflows/weekly.yml. In a fresh Python 3.12 virtual environment install the Makerroom integrated requirements with the Frontroom and django-backroom lines removed, plus all five Git references from compatibility/rooms.txt. The script checks the installed Git sources and confirms that Mailroom and Roomkit pin the same Ledgerroom revision before replacing it with the working tree. Recreate the baseline environment before repeating. Keep consumer pins on the tested runtime commit when a later Ledgerroom commit changes only CI and documentation. This avoids circular Git pins.

The weekly workflow also runs the PostgreSQL worker benchmark and records throughput in the job summary. Compare several runs before investigating a slowdown. Shared runners vary. The Django development branch job is advisory. See the installed commit in its pip freeze output.

Install `.[django,s3]` and `moto[s3]==5.2.7` in a disposable environment, then run `python -m ci.archive_emulator` to exercise the RustFS contract against Moto. The emulator tests client behavior. Only a real deployment can verify retention enforcement for that deployment.

Run `sh ci/maintenance.sh ../django-roomkit` from this checkout to exercise
the maintenance lab with the candidate package in a temporary environment.
It uses the same PostgreSQL switch and runs all three dispatchers on each
database. Providers are local doubles. Use the weekly workflow's Roomkit
revision, which includes the separate maintenance dependency set.

## Beta rehearsal

Follow [the release runbook](docs/release.md). For a proposed change to
the public contract, inspect the diff from
`PYTHONPATH=. python ci/api_contract.py --show` in a Django environment
with the S3 extra installed. Update ci/api.json only after reviewing
compatibility, migration instructions and tests. The release job checks
the wheel independently. Run `python ci/docs.py` for the executable guides.

## Editable installation

Run `python -m pip install -e '.[django]'` from the checkout. Reinstall
older editable builds to refresh the path. The editable environment puts
the checkout root on the import path, so use a dedicated virtual environment.
Run `sh ci/editable.sh` to exercise a consumer next to a same-named checkout.
Wheels include only the Ledgerroom package.
