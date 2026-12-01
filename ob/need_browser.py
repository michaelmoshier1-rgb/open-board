"""Prints need=true when today's nfelo ratings still need pulling (tells the workflow to install Chromium)."""
import os

from . import ratings
from .util import now_et

need = any(ratings.needs_refresh(s, now_et()) for s in ("nfl",))
out = os.environ.get("GITHUB_OUTPUT")
line = f"need={'true' if need else 'false'}"
if out:
    with open(out, "a") as f:
        f.write(line + "\n")
print(line)
