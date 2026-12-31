"""Serial, private SQLite checkpoint drill. Run as python -m ci.projection_contract."""

import json
from functools import partial
from importlib import import_module
from io import StringIO
from pathlib import Path
import subprocess
import sys
import tempfile

from ledgerroom.projections import Projection, StrictProjection
from tests.test_strict_projections import event, unstable, safe, EXPECTED


def exercise(path: Path, seed: bool) -> None:
    settings = import_module("django.conf").settings
    settings.configure(
        INSTALLED_APPS=["ledgerroom.django"],
        DATABASES={
            "default": {"ENGINE": "django.db.backends.sqlite3", "NAME": str(path)}
        },
    )
    import_module("django").setup()
    management = import_module("django.core.management")
    snapshots = import_module("ledgerroom.django.projections")
    if seed:
        management.call_command("migrate", verbosity=0, interactive=False)
    store = import_module("ledgerroom.django.store").DjangoStore()
    cache = snapshots.DjangoSnapshots()
    old = [
        Projection(mode, 1, dict, partial(unstable, mode))
        for mode in ("order", "alias")
    ]
    new = StrictProjection("order", 2, dict, safe)
    if seed:
        store.append(event(1))
        for definition in [*old, new]:
            assert definition.run(store, "1", "s", snapshots=cache).revision == 1
        print("seeded three independent checkpoints")
        return

    assert store.read("1", "s") == (event(1),)
    assert store.read(1, "s") == ()
    assert store.projection_head(1, "s") == 0
    assert store.projection_page(1, "s", 0, 1) == ()
    assert store.read("01", "s") == ()
    store.append(event(2))
    original = tuple(store.read("1", "s"))
    for definition, full, resumed in [
        (old[0], "first", "second"),
        (old[1], {"a": [[7]], "b": [7]}, {"a": [[7]], "b": []}),
    ]:
        assert definition.run(store, "1", "s").state == full
        assert definition.run(store, "1", "s", snapshots=cache).state == resumed
        report = snapshots.inspect_projection(definition, "1", "s", verify=True)
        assert report["status"] == "inconsistent"
        print(definition.name, "fresh", full, "resumed", resumed, report["status"])
    old_rows = [cache.load(item.key("1", "s")) for item in old]
    key = new.key("1", "s")
    prefix = cache.load(key)
    assert prefix.revision == 1
    assert new.run(store, "1", "s", snapshots=cache).state == EXPECTED
    verified = cache.load(key)
    for mode in ("order", "alias"):
        bad = StrictProjection("order", 2, dict, partial(unstable, mode))
        try:
            bad.run(store, "1", "s", snapshots=cache, rebuild=True, batch=2)
        except ValueError as exc:
            assert "revision 1" in str(exc)
            print(str(exc))
        else:
            raise AssertionError("accepted unsafe reducer")
        assert cache.load(key) == verified
    settings.LEDGERROOM_PROJECTIONS = {"v2": new}
    for action, options in [
        ("rebuild", {"apply": True, "generation": "checked"}),
        ("verify", {}),
    ]:
        report = json.loads(
            management.call_command(
                "ledger_projection",
                action,
                "v2",
                tenant="1",
                stream="s",
                batch=1,
                stdout=StringIO(),
                **options,
            )
        )
        assert report["status"] == "verified" and report["revision"] == 2
    assert cache.load(key) == verified == new.run(store, "1", "s")
    assert [cache.load(item.key("1", "s")) for item in old] == old_rows
    assert tuple(store.read("1", "s")) == original == (event(1), event(2))
    print("strict v2 verified; v1 checkpoints and source unchanged")


def main() -> None:
    if not __debug__:
        raise RuntimeError("Enable assertions")
    if len(sys.argv) == 1:
        with tempfile.TemporaryDirectory() as root:
            for phase in ("seed", "resume"):
                subprocess.run(
                    [sys.executable, "-m", "ci.projection_contract", phase, root],
                    check=True,
                )
    else:
        phase, root = sys.argv[1:]
        path = Path(root) / "private.sqlite3"
        assert phase in ("seed", "resume") and path.exists() == (phase == "resume")
        exercise(path, phase == "seed")


if __name__ == "__main__":
    main()
