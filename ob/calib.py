"""How much of the model's disagreement with the opener does the market confirm by the close?

Measured separately for spreads and totals. For every locked market (bet or not):
x = model line - opening line, y = closing line - opening line. slope = sum(x*y) / sum(x*x).
0.4 means the line moved 40% of the way to the model. Once CALIB_MIN games have closed,
that slope (clamped) becomes the blend weight (w for spreads, tw for totals).
"""
import os

from . import config as C
from .bets import all_locks
from .util import load, save

PATH = os.path.join(C.DATA, "calib.json")


def _line(market, odds):
    if not odds:
        return None
    return odds.get("sp_home") if market == "spread" else odds.get("tot")


def update(sport, games_by_id):
    """Track the last pre-game line for each locked market; freeze it when the game starts."""
    doc = load(PATH, {})
    changed = False
    for gid, recs in all_locks(sport).items():
        for market in C.MARKETS:
            rec = recs.get(market)
            if not rec:
                continue
            rows = doc.setdefault(sport, {}).setdefault(market, {})
            cur = rows.get(gid)
            if cur and cur.get("final"):
                continue
            if cur is None:
                s = rec.get("snap") or {}
                if s.get("line") is None or s.get("model") is None:
                    rows[gid] = {"final": True, "skip": True}
                    changed = True
                    continue
                cur = rows[gid] = {"open": s["line"], "model": s["model"], "close": None, "final": False}
                changed = True
            g = games_by_id.get(gid)
            if not g:
                continue
            if g["state"] != "pre":
                cur["final"] = True
                changed = True
                continue
            c = _line(market, g.get("odds"))
            if c is not None and c != cur.get("close"):
                cur["close"] = c
                changed = True
    if changed:
        save(PATH, doc)


def stats(sport, market):
    rows = [r for r in ((load(PATH, {}).get(sport) or {}).get(market) or {}).values()
            if r.get("final") and not r.get("skip") and r.get("close") is not None]
    sxx = sum((r["model"] - r["open"]) ** 2 for r in rows)
    sxy = sum((r["model"] - r["open"]) * (r["close"] - r["open"]) for r in rows)
    moved = [r for r in rows if abs(r["close"] - r["open"]) > 1e-9 and abs(r["model"] - r["open"]) > 1e-9]
    toward = sum((r["close"] - r["open"]) * (r["model"] - r["open"]) > 0 for r in moved)
    return {"n": len(rows), "slope": round(sxy / sxx, 3) if sxx > 0 else None,
            "toward": round(toward / len(moved), 3) if moved else None, "moved": len(moved)}


def weight(sport, market):
    s = stats(sport, market)
    default = C.SPORTS[sport]["w" if market == "spread" else "tw"]
    if s["n"] >= C.CALIB_MIN and s["slope"] is not None:
        lo, hi = C.W_CLAMP
        return min(hi, max(lo, s["slope"])), "measured", s
    return default, "default", s
