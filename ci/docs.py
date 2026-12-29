"""Exercise the complete quick starts in isolated interpreters."""

from pathlib import Path
import subprocess
import sys
import re

for filename in (
    "README.md",
    "docs/start.md",
    "docs/batches.md",
    "docs/schemas.md",
    "docs/first-delivery.md",
    "docs/projections.md",
    "docs/streams.md",
    "docs/adoption.md",
):
    source = Path(filename).read_text()
    block = source.split("```python\n", 1)[1].split("```")[0]
    subprocess.run([sys.executable, "-c", block], check=True)
for page in [Path("README.md"), *Path("docs").glob("*.md")]:
    for block in re.findall(r"```python\n(.*?)```", page.read_text(), re.S):
        compile(block, str(page), "exec")
    for link in re.findall(r"\]\(([^)]+)\)", page.read_text()):
        if "://" not in link and not (page.parent / link.split("#")[0]).exists():
            raise ValueError(f"{page}: missing {link}")
