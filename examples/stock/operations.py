"""One receipt changes inventory, event history and the outbox together."""

import json
from django import forms
from django.conf import settings
from .schemas import receipts, V1, V2
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import F
from engineroom import Engine, ModelResource, operation
from ledgerroom import Event, Collision, Conflict
from ledgerroom.django.store import DjangoStore
from .models import Stock

engine = Engine()
store = DjangoStore()


class ReceiptForm(forms.Form):
    delivery_id = forms.CharField(max_length=64)
    quantity = forms.IntegerField(min_value=1, max_value=10000)


class StaleReceipt(Exception):
    pass


def allowed(ctx, item):
    return (
        ctx.workspace == item.workspace
        and ctx.actor.kind == "user"
        and ctx.actor.issuer == "warehouse"
        and ctx.actor.key == item.receiver
        and ctx.on_behalf_of is None
    )


@transaction.atomic
def receive(ctx, item, *, delivery_id, quantity):
    if not allowed(ctx, item):
        raise PermissionDenied
    if str(item.revision) != ctx.expected_revision:
        raise StaleReceipt
    # Recheck scope, assignment and revision at the moment of the write.
    changed = Stock.objects.filter(
        pk=item.pk,
        workspace=ctx.workspace,
        receiver=ctx.actor.key,
        revision=item.revision,
    ).update(quantity=F("quantity") + quantity, revision=F("revision") + 1)
    if not changed:
        raise StaleReceipt
    legacy = getattr(settings, "STOCK_WRITE_V1", False)
    event = Event(
        ctx.workspace,
        f"stock:{item.pk}",
        item.revision + 1,
        f"delivery:{delivery_id}",
        V1 if legacy else V2,
        json.dumps(
            {("quantity" if legacy else "units"): quantity, "receiver": ctx.actor.key}
        ),
    )
    receipts.decode(event)
    try:
        return store.append(event)
    except (Conflict, Collision) as exc:
        raise StaleReceipt from exc


@engine.register
class Inventory(ModelResource):
    key = "inventory"
    model = Stock
    fields = ("quantity",)
    revision_field = "revision"

    def scope(self, ctx):
        return Stock.objects.filter(workspace=ctx.workspace)

    @operation(
        key="receive",
        version=1,
        form=ReceiptForm,
        allowed=allowed,
        conflict=StaleReceipt,
    )
    def receive_delivery(self, ctx, item, values):
        return receive(ctx, item, **values)


warehouse = engine.expose(
    name="warehouse",
    resource="inventory",
    actors=("user",),
    fields=("quantity",),
    operations=("receive",),
)


def replay(events):
    balance = 0
    for expected, event in enumerate(receipts.replay(events), 1):
        if event.source.revision != expected:
            raise ValueError("Unexpected event or revision")
        balance += event.payload["units"]
    return balance
