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

Run `sh ci/distribution.sh` with uv to install the source distribution twice, once per optional extra. In a disposable virtual environment with Roomkit's five-project dependencies, `sh ci/downstream.sh ../mailroom ../django-roomkit` replaces the installed Ledgerroom with this checkout and runs both consumers on SQLite. The workflow pins their commits and leaves Roomkit's published baseline untouched.

The weekly workflow also runs the PostgreSQL worker benchmark and records throughput in the job summary. Compare several runs before investigating a slowdown. Shared runners vary. The Django development branch job is advisory. See the installed commit in its pip freeze output.

Install `.[django,s3]` and `moto[s3]==5.2.7` in a disposable environment, then run `python -m ci.archive_emulator` to exercise the RustFS contract against Moto. The emulator tests client behavior. Only a real deployment can verify retention enforcement for that deployment.
