"""Check the only candidate wheel against an independently supplied digest."""

import hashlib
from pathlib import Path
import sys

(wheel,) = Path("candidate").glob("*.whl")
digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
print(wheel.name, digest)
if digest != sys.argv[1]:
    sys.exit("Wheel differs from the rehearsed candidate")
