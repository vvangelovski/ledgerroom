# Historical settlement and current visibility v2

Portable, read-only research vector for east/r1. EXPECTED.md was committed
before implementation. No production settings, peer packages or services
are required. Use Python 3.12+ with stdlib SQLite and a writable temp directory.

## Replay

From the checkout root, with the suite in protocol_v2, run the following
offline. Copying that directory alone also works. Only the optional public
Ledgerroom test skips when the sibling ledgerroom source is absent.

```sh
set -eu
export PYTHONDONTWRITEBYTECODE=1
timeout -k 1 10 python -S -m unittest discover -s protocol_v2 -v
out=$(mktemp)
timeout -k 1 4 python -S protocol_v2/visibility.py > "$out"
cmp protocol_v2/export.json "$out"
timeout -k 1 4 python -S protocol_v2/verify.py "$out"
```

With optional development tools on PATH, from protocol_v2 run
`ruff check *.py`, `ruff format --check *.py` and `mypy --strict *.py`.
The checkout-only import is dynamic. The suite itself has no third-party
imports. In phase one six tests ran on Python 3.13.18 with the research checkout and
again with local main 2241cb1's top-level Ledgerroom modules in a clean
temporary tree. The standalone run passed five and skipped the library test.

## Interpretation

visibility.py generates the ten fixed observations. History sequence is
distinct from the pinned receipt revision. Sequence 2 compensates the same
revision 1 receipt. Historical records the validity of the first settlement
even when the suffix conflicts. Only live is active. Undone and removed
are reversed, including when retained artifact bytes are gone. Rollback,
unavailable, missing and absent are unknown. Replaced, foreign and gap
conflict. See EXPECTED.md for both dimensions.

The interpretation is limited to this receipt and two-record grammar.
Mismatches take precedence over freshness. An otherwise matching prefix
behind the tip is unknown. A tip behind the supplied history is inconsistent.
A replayed settlement request must return the old receipt without appending
a third record. Duplicate or reordered history entries are conflicts.
No verdict authorizes writes, recreation, deletion or a subsequent use.

verify.py reads fewer than 65536 bytes of UTF-8 JSON. It independently
checks exact case membership, fields, nested values, types and record
ordering, then derives both outputs from the evidence. It rejects duplicate
keys, noninteger numbers, omitted compensation masquerading as a valid
prefix, relabelled receipts and falsified results. Row permutation is allowed.
This is corpus verification, not general receipt authentication.

## Evidence and limits

- Public Ledgerroom Event and MemoryStore exercise exact retries of both
  event IDs after compensation, changed-content collision and ordered read.
  The original settlement receipt can still be returned while current
  visibility is reversed. MemoryStore is volatile.
- test_restore.py uses disposable SQLite WAL and one bounded child writer.
  A read transaction pins settlement before compensation. The child commits
  compensation and retries both operations. The old snapshot remains at
  sequence 1. With independently supplied tip 2 it reports unknown, then
  a fresh read reports reversed. A pre-compensation backup is reopened
  read-only twice. The unsafe control infers its own tip and falsely reports
  active. A cached active decision likewise goes stale across the write.
  These are controlled interleavings. The SQLite journal is a test fixture.
- Trusted tip 2 is injected after the writer finishes. No independent tip
  service is implemented. test_same_height_fork models comparison against
  separately trusted exact history bytes. Equal heights alone cannot detect
  substitution. Trust in receipt identity, history integrity, artifact
  visibility and snapshot freshness is external. A real consumer must bind
  its use to the validated version under serialization or an equivalent
  atomic condition. Re-reading alone cannot close a later check/use gap.
  No power-loss, distributed atomicity or production readiness claim follows.

## Phase two cross-replay

Starting at 15eae4a, the frozen verifier accepted all ten observations in
each input. The supplied data yielded no case, receipt, sequence, artifact,
tip or verdict disagreements. Flow matched the local bytes. Store used
different JSON member order. The original export and verifier remain unchanged.

| Input | SHA256 of input bytes |
| --- | --- |
| export.json | 1caa044297e2a24179fdbef552502c03b55ef47df67e9647255b9b530452aaee |
| flow.json | 1caa044297e2a24179fdbef552502c03b55ef47df67e9647255b9b530452aaee |
| store.json | d8cca783335811233c9ab2a47deac9ff54f1e84e29d63e53089625c89ac218fd |

For the portable local replay run this from the checkout root.

```sh
timeout -k 1 8 python -B -S protocol_v2/replay.py
timeout -k 1 10 python -B -S -m unittest discover -s protocol_v2 -v
```

Append any additional JSON file paths as arguments to replay.py. Inputs
are bounded data. The reader validates the exact case shapes and recomputes
both labels. The projection independently recalculates both from the
evidence. Replay sorts rows by case and object keys lexically, preserving
history order, then encodes compact JSON without a trailing newline.
All three normalized SHA256 digests were
`4e661c8e827e327487255a4eed17d5bb1ba39bd2bd1d40832b05ffa7360528fa`.

The same 403 distinct mutations per input were rejected. These include
missing and duplicated cases, nested spoofs, swapped histories, reordered
and repeated records, omitted compensation with a lower tip and recomputed
labels, forged flags, numeric coercion, duplicate keys and invalid encoding.
Reversing the array of complete cases passes as a positive control.
The fixed case specification detects a rewritten undone row claiming to
be live. A standalone observation with both a rolled-back tip and history
is indistinguishable from a genuine earlier snapshot without an external
witness. These results establish agreement on projections only. They do
not verify peer implementations, freshness, authorization or safe reuse.

A local generator defect affected in-memory mutations. Changing the nested
compensation tenant of undone also changed removed and gap because their
histories shared receipt objects. The serialized fixture was unaffected.
Each generated case now gets an independent history. test_isolated_cases
mutates every nested receipt and checks that only its own row changes.

Eight tests passed in the checkout and with the top-level Ledgerroom modules
from main 2241cb1 in a fresh temporary tree. The standalone copy passed seven
and skipped only the optional MemoryStore test. Ruff check, format check and
strict mypy passed for all five Python files.
