"""Writes docs/data.json."""
import math
import os
from datetime import datetime, timedelta

from . import config as C
from .bets import CLOSES, GRADES, all_bets
from .util import load, save, to_et


GAME_HOURS = {"nfl": 3.25, "ncaaf": 3.5, "nba": 2.5, "ncaab": 2.1}


def results(slate):
    bets = all_bets()
    closes = {s: load(os.path.join(CLOSES, f"{s}.json"), {}) for s in C.ORDER}
    grades = {s: load(os.path.join(GRADES, f"{s}.json"), {}) for s in C.ORDER}
    tvmap = load(os.path.join(C.DATA, "tv.json"), {})
    log = []
    for b in bets:
        if b["id"] in C.VOID_BETS:
            continue
        row = dict(b)
        row.update(closes[b["sport"]].get(b["id"], {}) and {
            "close_line": closes[b["sport"]][b["id"]].get("line"),
            "close_price": closes[b["sport"]][b["id"]].get("price"),
            "clv": closes[b["sport"]][b["id"]].get("clv"),
            "clv_ev": closes[b["sport"]][b["id"]].get("clv_ev"),
            "line_move": closes[b["sport"]][b["id"]].get("line_move"),
            "close_final": closes[b["sport"]][b["id"]].get("final")})
        tv = tvmap.get(f"{b['sport']}|{b.get('game')}")
        if tv:
            row["tv"] = tv.get("tv")
        gr = grades[b["sport"]].get(b["id"])
        row["result"] = gr["result"] if gr else "pending"
        row["profit"] = gr["profit"] if gr else 0.0
        row["final"] = gr["final"] if gr else None
        if gr:  # when the result landed; older grades have no stamp, so estimate the final whistle
            row["graded_at"] = gr.get("graded_at") or (
                (to_et(b["start_et"]) + timedelta(hours=GAME_HOURS.get(b["sport"], 2.5))).isoformat(timespec="minutes")
                if b.get("start_et") else None)
        log.append(row)
    log.sort(key=lambda r: (r["date"], r.get("start_et") or "", r["sport"]))
    graded = [r for r in log if r["result"] in ("win", "loss", "push")]
    units = sum(r["profit"] for r in graded)
    risked = sum(r["units"] for r in graded if r["result"] != "push")
    clvs = [r["clv"] for r in log if r.get("clv") is not None and r.get("close_final")]
    moves = [r["line_move"] for r in log if r.get("line_move") is not None and r.get("close_final")]
    days = {}
    for r in log:
        d = days.setdefault(r["date"], {"date": r["date"], "units": 0.0, "w": 0, "l": 0, "p": 0, "pending": 0})
        if r["result"] == "pending":
            d["pending"] += 1
        else:
            d["units"] += r["profit"]
            d[{"win": "w", "loss": "l", "push": "p"}[r["result"]]] += 1
    daily = sorted(days.values(), key=lambda d: d["date"])
    cum, series = 0.0, []
    for d in daily:
        if d["w"] + d["l"] + d["p"] == 0:
            continue
        cum += d["units"]
        series.append({"date": d["date"], "units": round(cum, 2), "day": round(d["units"], 2)})
    today = days.get(slate, {"units": 0.0, "w": 0, "l": 0, "p": 0, "pending": 0})
    by_sport = []
    for s in C.ORDER:
        sub = [r for r in graded if r["sport"] == s]
        if any(r["sport"] == s for r in log):
            u = sum(r["profit"] for r in sub)
            rk = sum(r["units"] for r in sub if r["result"] != "push")
            sc = [r["clv"] for r in log if r["sport"] == s and r.get("clv") is not None and r.get("close_final")]
            mk = {}
            for m in C.MARKETS:
                ms = [r for r in sub if r["kind"] == m]
                mk[m] = {"w": sum(r["result"] == "win" for r in ms), "l": sum(r["result"] == "loss" for r in ms),
                         "p": sum(r["result"] == "push" for r in ms), "units": round(sum(r["profit"] for r in ms), 2)}
            by_sport.append({"key": s, "sport": C.SPORTS[s]["label"], "markets": mk, "w": sum(r["result"] == "win" for r in sub),
                             "l": sum(r["result"] == "loss" for r in sub), "p": sum(r["result"] == "push" for r in sub),
                             "units": round(u, 2), "roi": round(u / rk, 4) if rk else None,
                             "clv": round(sum(sc) / len(sc), 4) if sc else None, "clv_n": len(sc),
                             "beat": round(sum(c > 0 for c in sc) / len(sc), 4) if sc else None,
                             "pending": sum(r["result"] == "pending" for r in log if r["sport"] == s),
                             "today": {"units": round(sum(r["profit"] for r in sub if r["date"] == slate), 2),
                                       "w": sum(r["result"] == "win" for r in sub if r["date"] == slate),
                                       "l": sum(r["result"] == "loss" for r in sub if r["date"] == slate),
                                       "p": sum(r["result"] == "push" for r in sub if r["date"] == slate),
                                       "n": sum(r["sport"] == s and r["date"] == slate for r in log),
                                       "pending": sum(r["sport"] == s and r["date"] == slate and r["result"] == "pending" for r in log)}})
    markets = {}
    for m in C.MARKETS:
        ms = [r for r in graded if r["kind"] == m]
        u = sum(r["profit"] for r in ms)
        rk = sum(r["units"] for r in ms if r["result"] != "push")
        mc = [r["clv"] for r in log if r["kind"] == m and r.get("clv") is not None and r.get("close_final")]
        markets[m] = {"w": sum(r["result"] == "win" for r in ms), "l": sum(r["result"] == "loss" for r in ms),
                      "p": sum(r["result"] == "push" for r in ms), "units": round(u, 2),
                      "roi": round(u / rk, 4) if rk else None,
                      "clv": round(sum(mc) / len(mc), 4) if mc else None, "clv_n": len(mc),
                      "pending": sum(r["result"] == "pending" for r in log if r["kind"] == m)}
    return {
        "markets": markets,
        "summary": {"w": sum(r["result"] == "win" for r in graded), "l": sum(r["result"] == "loss" for r in graded),
                    "p": sum(r["result"] == "push" for r in graded), "units": round(units, 2),
                    "roi": round(units / risked, 4) if risked else None,
                    "pending": sum(r["result"] == "pending" for r in log)},
        "today": {"date": slate, "units": round(today["units"], 2), "w": today["w"], "l": today["l"],
                  "p": today["p"], "pending": today["pending"]},
        "clv": {"avg": round(sum(clvs) / len(clvs), 4) if clvs else None,
                "beat": round(sum(c > 0 for c in clvs) / len(clvs), 4) if clvs else None,
                "n": len(clvs), "avg_move": round(sum(moves) / len(moves), 2) if moves else None},
        "series": series,
        "events": [{"t": r["graded_at"], "u": round(r["profit"], 4), "r": 0 if r["result"] == "push" else r["units"]}
                   for r in sorted(graded, key=lambda r: r.get("graded_at") or "") if r.get("graded_at")],
        "first_lock": min((r.get("locked_at") or r["date"] for r in log), default=None),
        "daily": [dict(d, units=round(d["units"], 2)) for d in reversed(daily)],
        "by_sport": by_sport,
        "log": list(reversed(log)),
    }


def clv_intraday(now, slate, log):
    """Average CLV of today's locked bets (live closes before tip, final closes after), one point per run.
    Kept in data/clv_intraday/<date>.json so the page can draw how it moved through the day."""
    path = os.path.join(C.DATA, "clv_intraday", f"{slate}.json")
    hist = [p for p in load(path, []) if p.get("nv")]   # drop points saved before CLV was no-vig
    today = [r for r in log if r["date"] == slate and r.get("clv") is not None]
    if today:
        pt = {"t": now.isoformat(timespec="minutes"), "avg": round(sum(r["clv"] for r in today) / len(today), 4),
              "n": len(today), "final": sum(1 for r in today if r.get("close_final")), "nv": 1}
        evs = [r["clv_ev"] for r in today if r.get("clv_ev") is not None]
        pt["ev"] = round(sum(evs) / len(evs), 4) if evs else None   # expected ROI per 1u at today's no-vig closes
        if not hist or hist[-1]["t"] != pt["t"]:
            hist.append(pt)
        save(path, hist, compact=True)
    return {"date": slate, "points": hist}


MIN_CONF_GAMES = 15


def _clustered(rows, key):
    """Mean of rows[key] and its standard error, clustered by game (a game's spread and total move together)."""
    x = [r for r in rows if r.get(key) is not None]
    n = len(x)
    if n < 2:
        return None
    m = sum(r[key] for r in x) / n
    groups = {}
    for r in x:
        groups.setdefault((r["sport"], str(r["game"])), []).append(r[key] - m)
    G = len(groups)
    if G < MIN_CONF_GAMES:   # with only a handful of games the error estimate itself is unreliable
        return None
    var = sum(sum(g) ** 2 for g in groups.values()) / n ** 2 * G / (G - 1)
    return m, math.sqrt(var), n, G


def edge_confidence(rows):
    """P(true long-term no-vig CLV > 0) from closed bets, plus expected ROI at the close."""
    closed = [r for r in rows if r.get("clv") is not None and r.get("close_final")]
    c = _clustered(closed, "clv")
    if not c or c[1] <= 0:
        return None
    m, se, n, G = c
    out = {"p": round(0.5 * (1 + math.erf(m / se / math.sqrt(2))), 4), "n": n, "games": G, "m": round(m, 4)}
    e = _clustered(closed, "clv_ev")
    if e:
        out.update(roi=round(e[0], 4), roi_se=round(e[1], 4))
    return out


def confidence_series(rows, now):
    """One point per run (when it changes), backfilled by day the first time."""
    path = os.path.join(C.DATA, "confidence.json")
    hist = load(path, None)
    if hist is None:
        hist = []
        today = now.strftime("%Y-%m-%d")
        for d in sorted({r["date"] for r in rows if r.get("clv") is not None and r.get("close_final") and r["date"] < today}):
            pt = edge_confidence([r for r in rows if r["date"] <= d])
            if pt:
                hist.append(dict(pt, t=f"{d}T23:59"))
    pt = edge_confidence(rows)
    if pt and (not hist or (hist[-1]["p"], hist[-1]["n"]) != (pt["p"], pt["n"])):
        hist.append(dict(pt, t=now.isoformat(timespec="minutes")))
    save(path, hist, compact=True)
    return hist


def projection(rows, slate, days=30):
    """Expected units over the next `days`: expected ROI x bets per day over the last week x 1u."""
    pt = edge_confidence(rows)
    if not pt or "roi" not in pt:
        return None
    end = datetime.strptime(slate, "%Y-%m-%d")
    start = (end - timedelta(days=6)).strftime("%Y-%m-%d")
    first = min(r["date"] for r in rows)
    span = (end - datetime.strptime(max(start, first), "%Y-%m-%d")).days + 1
    bpd = sum(1 for r in rows if start <= r["date"] <= slate) / span
    return {"roi": pt["roi"], "roi_se": pt["roi_se"], "bets_per_day": round(bpd, 1), "days": days, "unit": C.UNIT}


def build(now, slate, boards, meta):
    out = {"updated": now.isoformat(), "slate": slate, "threshold": C.EDGE_THRESHOLD,
           "calib_min": C.CALIB_MIN,
           "sports": [{"key": s, "label": C.SPORTS[s]["label"], 
                       **meta.get(s, {})} for s in C.ORDER],
           "boards": boards, "results": results(slate)}
    out["results"]["clv_today"] = clv_intraday(now, slate, out["results"]["log"])
    out["results"]["confidence"] = confidence_series(out["results"]["log"], now)
    out["results"]["projection"] = projection(out["results"]["log"], slate)
    save(os.path.join(C.DOCS, "data.json"), out, compact=True)
