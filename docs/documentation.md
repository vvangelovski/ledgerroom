# Verify and build the handbook

The source of each tutorial is the Markdown the reader sees. The documentation
check compiles Python snippets, runs standalone tutorials in fresh interpreters
and checks repository links. The release rehearsal also runs tutorials against
the installed candidate outside the checkout.

## Run locally

Use a Python 3.12 virtual environment at the repository root.

```sh
python -m pip install '.[django,s3]' -r ci/docs-requirements.txt
python ci/docs.py
python -m mkdocs build --strict --site-dir site
python -m mkdocs serve --dev-addr 127.0.0.1:8000
```

Visit [the local site](http://127.0.0.1:8000/) and search for a symptom
such as **Collision**, **lost** or **dead**. The generated site includes a
local search index. No deployment or cloud account is needed.

## What gets checked

| Exercise | Expected evidence |
| --- | --- |
| [Migration boundary](migration.md) | A historical opening and a live event yield one notification intent |
| [Bulk import](imports.md) | No partial writes or duplicate jobs after retry |
| [Capacity calculation](performance.md) | A recovery deadline determines the required effect rate |
| [Prefetch](prefetch.md) | One receiver rejection leaves two successful jobs acknowledged |
| [Diagnostics](diagnostics.md) | A dead letter produces an actionable recommendation |
| [Inspection](start.md) | An identical retry preserves one event and conflicting writes fail |
| [First delivery](first-delivery.md) | Rollback leaves no work, then one committed delivery succeeds |
| [Existing model](adoption.md) | The model and event share a transaction |
| [Batch recovery](batches.md) | Two parked jobs produce two receiver effects after redrive |
| [Projection](projections.md) | Cached and uncached balances agree |
| [Long streams](streams.md) | Concurrent appends stay outside the captured head |
| [Schemas](schemas.md) | Old payloads satisfy the current reader |

Configuration snippets and commands that need real credentials are not
automatically run. Live verification requires a separately approved
[sandbox check](aws-sandbox.md). The [recovery drill](recovery.md) uses
disposable storage.

## Editorial checks

The reference projects informed three changes. The
[django-pghistory quick start](https://django-pghistory.readthedocs.io/en/latest/)
makes the capture choice visible early. The
[django-simple-history issue guide](https://django-simple-history.readthedocs.io/en/latest/common_issues.html)
organizes exceptions by symptom. The
[eventsourcing tutorial](https://eventsourcing.readthedocs.io/en/stable/)
builds toward projections. This handbook links each choice to a runnable
failure case, then to the recovery procedure and API contract. The comparison
is editorial. No independent reader study has measured time to completion.
