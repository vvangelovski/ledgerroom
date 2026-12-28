"""Run only against the disposable in-memory example database."""

import os
import django


def main():
    os.environ["DJANGO_SETTINGS_MODULE"] = "examples.stock.settings"
    django.setup()
    from django.core.management import call_command
    from engineroom import ActorRef, CallContext
    from .models import Stock
    from .operations import warehouse, store, replay

    call_command("migrate", run_syncdb=True, verbosity=0)
    item = Stock.objects.create(workspace="north", receiver="alice")
    for n, (delivery, revision, qty) in enumerate(
        [("A", 0, 4), ("A", 0, 4), ("A", 1, 4), ("B", 1, 3)]
    ):
        ctx = CallContext(
            actor=ActorRef("user", "warehouse", "alice"),
            workspace="north",
            correlation_id=f"request-{n}",
        )
        result = warehouse.execute(
            ctx,
            item.pk,
            operation="receive",
            version=1,
            expected_revision=str(revision),
            data={"delivery_id": delivery, "quantity": qty},
        )
        item.refresh_from_db()
        print(
            f"Delivery {delivery} at revision {revision} -> {result.status.value}, stock {item.quantity}"
        )
    history = store.read("north", f"stock:{item.pk}")
    print(f"Replayed {len(history)} events, stock {replay(history)}")
    store.drain(lambda event: print("Delivered", event.event_id))


if __name__ == "__main__":
    main()
