"""Exercise the complete quick starts in isolated interpreters."""

from pathlib import Path
import subprocess
import sys
import re

root = Path(__file__).resolve().parents[1]
flags = ["-I"] if sys.flags.isolated else []
if not __debug__:
    raise RuntimeError("Tutorials require assertions")
for filename in (
    "README.md",
    "docs/start.md",
    "docs/prefetch.md",
    "docs/diagnostics.md",
    "docs/imports.md",
    "docs/migration.md",
    "docs/performance.md",
    "docs/batches.md",
    "docs/schemas.md",
    "docs/first-delivery.md",
    "docs/projections.md",
    "docs/streams.md",
    "docs/adoption.md",
):
    source = (root / filename).read_text()
    block = source.split("```python\n", 1)[1].split("```")[0]
    print(f"Running {filename}", flush=True)
    subprocess.run([sys.executable, *flags, "-c", block], check=True)
for page in [root / "README.md", *(root / "docs").glob("*.md")]:
    for block in re.findall(r"```python\n(.*?)```", page.read_text(), re.S):
        compile(block, str(page), "exec")
    for link in re.findall(r"\]\(([^)]+)\)", page.read_text()):
        if "://" not in link and not (page.parent / link.split("#")[0]).exists():
            raise ValueError(f"{page}: missing {link}")
