# Inspect stock history in Backroom

Start from the Ledgerroom checkout in a fresh Python 3.12 environment with Git installed.

```sh
python -m pip install '.[django,s3]' 'Django~=5.2.0' -r examples/stock/requirements.txt -r examples/history/requirements.txt
python -m examples.history
```

Open the loopback URL and use the temporary credentials printed in the terminal. Stop with Ctrl+C. The database lives only in memory. The page is built with Backroom on a separate Django admin site.

1. Search for `demo-0`. Open the receipt to see four units at revision one. The demo deliberately fails an archive attempt. The row shows the count and last failure time.
2. Open `demo-1`. The same stream now has seven units. Its event is still pending because the worker stopped at the first failure.
3. The viewer reads the stream up to the selected revision. Missing revisions or unsupported event types prevent reconstruction. This demo assumes every stock stream starts at zero.

Only active staff superusers can enter. They can see all workspaces. The site offers no edit, delete or retry actions. Do not expose the demo server to other users. The viewer excludes raw payloads and exception text. Failure counts cover exceptions from the archive backend while a row is pending. Successful acknowledgment removes those counters. A saved retention deadline is a past observation.

## Local verification

```sh
python -m django test tests examples.stock.checks examples.history.checks --settings=examples.history.settings
```

For concurrent writers, start Podman and run either backend from the repository root.

```sh
python -m pip install 'psycopg[binary]' 'PyMySQL[rsa]'
sh examples/history/podman.sh postgresql
sh examples/history/podman.sh mysql
```

Each invocation creates a fresh container on a random loopback port with a random password, runs the suite and stops that container on exit. No host volumes are mounted. Images remain cached. MySQL uses PyMySQL in the test process only.

Three races use eight independent connections each. Competing stock commands must yield one winner and seven conflicts. Competing event IDs must create one record. Identical retries must return the same event to every caller and queue one delivery. AWS calls use botocore stubs.
