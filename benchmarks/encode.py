"""Compare complete event construction on small synthetic payloads."""

from ledgerroom import Event, __version__
import json
import timeit

for size in (32, 4096, 65536):
    data = {"when": "Tuesday", "detail": "é" * (size // 8), "a": [1, None, True]}
    kw = dict(tenant="a", stream="b", revision=1, event_id="c", kind="d")
    raw = json.dumps(data)
    assert Event(**kw, body=raw) == Event.from_payload(**kw, payload=data)
    for method, func in [
        ("json", lambda kw=kw, raw=raw: Event(**kw, body=raw)),
        ("payload", lambda kw=kw, data=data: Event.from_payload(**kw, payload=data)),
    ]:
        n = max(32, 300000 // size)
        print(
            json.dumps(
                dict(
                    version=__version__,
                    method=method,
                    bytes=len(raw),
                    us=[t * 1e6 / n for t in timeit.repeat(func, number=n, repeat=11)],
                )
            )
        )
