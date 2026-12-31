# Independent v2 expectations before implementation

| Observation | Historical | Current |
| --- | --- | --- |
| live | true | active |
| undone | true | reversed |
| removed | true | reversed |
| rollback | true | unknown |
| unavailable | true | unknown |
| missing | true | unknown |
| replaced | true | conflict |
| foreign | true | conflict |
| gap | true | conflict |
| absent | false | unknown |

A bad second record cannot erase a valid first settlement. Malformed first
records cannot establish history. A matching compensation is terminal.
Replaying settlement must never reactivate it. Missing compensation with
an independently retained higher tip must block current use. A scalar tip
cannot distinguish equal-height branches. Reject inconsistent authenticated
snapshots outside the projection. A decision made before compensation is
unsafe to reuse after compensation. Reject changed identities, duplicate
cases, spoofed verdicts, numeric coercion and unsupported record shapes.
No observation grants write authority.
