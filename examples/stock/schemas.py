"""Wire formats are independent of the Engineroom command version."""

from ledgerroom.schema import Family, Registry

V1 = "stock.received.v1"
V2 = "stock.received.v2"


def upgrade(receipt):
    if set(receipt) != {"quantity", "receiver"}:
        raise ValueError
    return dict(units=receipt["quantity"], receiver=receipt["receiver"])


def validate(receipt):
    if (
        set(receipt) != {"units", "receiver"}
        or type(receipt["units"]) is not int
        or not 1 <= receipt["units"] <= 10000
    ):
        raise ValueError
    if (
        not isinstance(receipt["receiver"], str)
        or not 1 <= len(receipt["receiver"]) <= 64
    ):
        raise ValueError


receipts = Registry(Family(V2, validate, ((V1, upgrade),)))
