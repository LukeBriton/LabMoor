"""Run from the project root with an existing empty out/ directory."""

import sys
import time
from pathlib import Path

from helper import message

steps = int(sys.argv[1])
if not 1 <= steps <= 600:
    raise SystemExit(2)
for i in range(steps):
    print(i, message(), flush=True)
    time.sleep(1)
print("finished", file=sys.stderr)
Path("out/report.txt").write_text(message() + "\n", encoding="utf-8")
