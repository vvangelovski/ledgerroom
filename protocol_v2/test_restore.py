"""One disposable writer and a pinned reader. The tip is external test input."""

from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from visibility import Row, observe, record, target


def append(connection: sqlite3.Connection, n: int) -> None:
    raw = json.dumps(record(n), sort_keys=True)
    with connection:
        connection.execute("begin immediate")
        prior = connection.execute(
            "select entry from history where seq=?", (n,)
        ).fetchone()
        if prior:
            if prior != (raw,):
                raise ValueError("conflicting retry")
            return
        if n != 1 + connection.execute("select count(*) from history").fetchone()[0]:
            raise ValueError("gap")
        connection.execute("insert into history values(?,?)", (n, raw))


def read(connection: sqlite3.Connection) -> list[Row]:
    return [
        json.loads(raw)
        for (raw,) in connection.execute("select entry from history order by seq")
    ]


def compensate(path: Path) -> None:
    with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=2)) as c:
        append(c, 2)
        append(c, 1)
        append(c, 2)
        if read(c) != [record(1), record(2)]:
            raise ValueError("revival")


class Restore(unittest.TestCase):
    def test_interleaving(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d).resolve()
            live = root / "current"
            old = root / "prior"
            with closing(sqlite3.connect(live, timeout=2)) as reader:
                self.assertEqual(
                    reader.execute("pragma journal_mode=WAL").fetchone(), ("wal",)
                )
                reader.execute(
                    "create table history(seq integer primary key,entry text not null)"
                )
                append(reader, 1)
                with closing(sqlite3.connect(old)) as copy:
                    reader.backup(copy)
                    # A sealed backup must open read-only without WAL sidecars.
                    self.assertEqual(
                        copy.execute("pragma journal_mode=DELETE").fetchone(),
                        ("delete",),
                    )
                reader.execute("begin")
                early = read(reader)
                cached = observe(target(), early, 1, "alpha")
                self.assertEqual(cached, (True, "active"))
                # The read transaction is already pinned before the child starts.
                subprocess.run(
                    [
                        sys.executable,
                        "-B",
                        "-S",
                        str(Path(__file__).resolve()),
                        "--writer",
                        str(live),
                    ],
                    timeout=5,
                    check=True,
                )
                # Assume a separate trusted observer confirms the new tip.
                tip = 2
                self.assertEqual(read(reader), early)
                self.assertEqual(
                    observe(target(), read(reader), tip, "alpha"), (True, "unknown")
                )
                reader.commit()
                fresh = read(reader)
                self.assertEqual(fresh, [record(1), record(2)])
                self.assertEqual(
                    observe(target(), fresh, tip, "alpha"), (True, "reversed")
                )
                self.assertNotEqual(cached, observe(target(), fresh, tip, "alpha"))
                self.assertEqual(
                    observe(target(), fresh, tip, None), (True, "reversed")
                )
            for _ in range(2):
                with closing(
                    sqlite3.connect(old.as_uri() + "?mode=ro", uri=True, timeout=2)
                ) as restored:
                    prefix = read(restored)
                    self.assertEqual(prefix, early)
                    self.assertEqual(
                        observe(target(), prefix, tip, "alpha"), (True, "unknown")
                    )
                    # Unsafe control derives freshness from the rolled-back file.
                    self.assertEqual(
                        observe(target(), prefix, len(prefix), "alpha"),
                        (True, "active"),
                    )


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--writer":
        compensate(Path(sys.argv[2]))
    else:
        unittest.main()
