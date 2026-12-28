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
