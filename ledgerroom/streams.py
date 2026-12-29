"""Revision-based reads over an append-only prefix."""

from dataclasses import dataclass
from . import Event, Conflict


@dataclass(frozen=True)
class Page:
    events: tuple[Event, ...]
    head: int
    after: int

    @property
    def more(self):
        return self.after < self.head


def read_page(store, tenant, stream, *, after=0, limit=500, head=None):
    """Pass the previous page's head and after to continue the same prefix."""
    if type(limit) is not int or not 1 <= limit <= 1000:
        raise ValueError("limit must be 1..1000")
    if type(after) is not int or after < 0:
        raise ValueError("Invalid cursor")
    if head is None:
        head = store.projection_head(tenant, stream)
    if type(head) is not int or head < after:
        raise ValueError("Invalid head or cursor")
    size = min(limit, head - after)
    rows = tuple(store.projection_page(tenant, stream, after, size)) if size else ()
    if len(rows) != size or any(
        (row.tenant, row.stream, row.revision) != (tenant, stream, n)
        for n, row in enumerate(rows, after + 1)
    ):
        raise Conflict("Incomplete or unexpected stream prefix")
    return Page(rows, head, after + size)


def iter_events(store, tenant, stream, *, after=0, batch=500, head=None):
    """Capture the head at first iteration. Keep at most one page between yields."""
    while True:
        page = read_page(store, tenant, stream, after=after, limit=batch, head=head)
        yield from page.events
        if not page.more:
            return
        head, after = page.head, page.after
        del page
