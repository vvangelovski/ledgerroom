"""Schema 1 is permanent. Keep this independent of the dataclass layout."""

import json

MAX_EVENT = 64 * 1024 * 1024


def envelope(event):
    fields = dict(
        tenant=event.tenant,
        stream=event.stream,
        revision=event.revision,
        event_id=event.event_id,
        kind=event.kind,
        body=event.body,
    )
    return json.dumps(
        dict(schema=1, event=fields), sort_keys=True, separators=(",", ":")
    ).encode()


def decode(raw):
    from . import Event

    data = json.loads(raw)
    if (
        not isinstance(data, dict)
        or type(data.get("schema")) is not int
        or data["schema"] != 1
    ):
        raise ValueError("Unsupported event envelope schema")
    event = Event(**data["event"])
    if envelope(event) != raw:
        raise ValueError("Noncanonical event envelope")
    return event
