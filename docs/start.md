# Record an inspection twice

An event describes a fact that already happened. Its **stream** groups the
history of one job. Its **revision** is the position inside that stream.
Its **event ID** identifies one fact across the entire tenant. Two jobs
can both have revision 1. They must use distinct event IDs within one tenant.

## Install a local checkout

Use Python 3.12 or later. From the repository root on macOS or Linux run

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
```

On Windows use `py -3.12 -m venv .venv` and
`.venv\Scripts\Activate.ps1` in PowerShell, then the same pip command.
The beta instructions use a source checkout. No PyPI release is required.

## Try the failure cases

Save this as `inspection.py`, outside the package directory. Run
`python inspection.py`. No external service is involved.

```python
from dataclasses import replace
from ledgerroom import Collision, Conflict, Event, MemoryStore

store = MemoryStore()
inspection = Event.from_payload(
    tenant="north", stream="job/42", revision=1,
    event_id="inspection-92", kind="inspection.reported.v1",
    payload={"requires_repair": True, "parts": ["valve"]},
)
store.append(inspection)
assert store.append(inspection) == inspection

def rejects(error, candidate):
    try:
        store.append(candidate)
    except error:
        return
    raise AssertionError("Unexpected append")

rejects(Collision, replace(inspection, body="{}"))
rejects(Conflict, replace(inspection, event_id="new", revision=3))

events = store.read("north", "job/42")
assert len(events) == 1
assert events[0].payload["parts"] == ("valve",)
assert store.read("south", "job/42") == ()
print(events[0].kind, events[0].revision)
```

You should see `inspection.reported.v1 1`. Change revision 3 to 2 in
the last rejection check and the assertion will fail. Revision 2 is valid.
The exercise catches only the expected error, so an unrelated failure
cannot pass silently.

## Carry this into a real application

Generate the event ID once per fact, before the first network attempt.
Reuse the original values on retry, including any timestamp. When the
business row also changes, give the command its own receipt and transaction.
An event retry alone cannot replay an HTTP response or undo a second debit.

Continue with [one database transaction](first-delivery.md), or use
[the API reference](api.md#event-fields) to inspect the wire fields.
