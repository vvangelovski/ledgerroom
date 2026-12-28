from django.contrib.auth import get_user_model
from engineroom import ActorRef, CallContext, Status
from examples.stock.models import Stock
from examples.stock.operations import warehouse, store


class OfflineArchive:
    def store(self, event):
        raise OSError("simulated archive outage")


def seed(password):
    get_user_model().objects.create_superuser("operator", password=password)
    item = Stock.objects.create(workspace="north", receiver="alice")
    for revision, quantity in enumerate((4, 3)):
        ctx = CallContext(
            actor=ActorRef("user", "warehouse", "alice"),
            workspace="north",
            correlation_id=str(revision),
        )
        outcome = warehouse.execute(
            ctx,
            item.pk,
            operation="receive",
            version=1,
            expected_revision=str(revision),
            data={"delivery_id": f"demo-{revision}", "quantity": quantity},
        )
        if outcome.status != Status.OK:
            raise RuntimeError(outcome.status)
    try:
        store.archive(OfflineArchive())
    except OSError:
        pass
