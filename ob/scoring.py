"""Team scoring ratings for over/unders (NFL, NBA, NCAAF), refreshed once a day.

Every completed game this season is fit as
    points(team vs opp) = league avg + offense(team) + defense(opp) +/- half the home edge
by alternating ridge regression. `tshrink` games of league-average play are added to each team
so early-season numbers aren't taken at face value.
NCAAB uses Barttorvik's adjusted efficiencies and tempo instead (pulled with the spread ratings).
"""
import os
from datetime import datetime, timedelta

from . import config as C
from .espn import scoreboard
from .util import load, now_et, save, to_et, ymd

START = {"nba": (10, 1), "nfl": (9, 1), "ncaaf": (8, 20)}


def path(sport):
    return os.path.join(C.DATA, "ratings", f"{sport}_scoring.json")


def _games(sport, now):
    m, d = START[sport]
    yr = now.year if now.month >= 8 else now.year - 1
    a = datetime(yr, m, d)
    end = datetime(now.year, now.month, now.day) - timedelta(days=1)
    out, seen = [], set()
    while a <= end:
        b = min(a + timedelta(days=27), end)
        for g in scoreboard(sport, date=ymd(a), date_to=ymd(b))["games"]:
            if g["completed"] and g["id"] not in seen and g["home"]["score"] is not None:
                seen.add(g["id"])
                out.append(g)
        a = b + timedelta(days=1)
    return out


def fit(sport, games):
    cfg = C.SPORTS[sport]
    lam = cfg["tshrink"]
    rows = []   # (team, opp, points, home_sign)
    for g in games:
        h, a = g["home"]["id"], g["away"]["id"]
        hs = 0 if g["neutral"] else 1
        rows.append((h, a, g["home"]["score"], hs))
        rows.append((a, h, g["away"]["score"], -hs))
    if len(rows) < 40:
        return None
    lg = sum(r[2] for r in rows) / len(rows)
    off, dfn = {}, {}
    half = cfg["hfa"] / 2
    for _ in range(30):
        acc = {}
        for t, o, p, s in rows:
            acc.setdefault(t, []).append(p - lg - dfn.get(o, 0) - s * half)
        off = {t: sum(v) / (len(v) + lam) for t, v in acc.items()}
        acc = {}
        for t, o, p, s in rows:
            acc.setdefault(o, []).append(p - lg - off.get(t, 0) - s * half)
        dfn = {t: sum(v) / (len(v) + lam) for t, v in acc.items()}
    gp = {}
    for t, o, _, _ in rows:
        gp[t] = gp.get(t, 0) + 1
    return {"lg": round(lg, 2), "off": {k: round(v, 2) for k, v in off.items()},
            "def": {k: round(v, 2) for k, v in dfn.items()}, "gp": gp, "games": len(games)}


def load_scoring(sport, now):
    if sport not in START:
        return None
    cur = load(path(sport))
    if cur and (cur.get("date") == ymd(now) or now.hour < C.RATINGS_REFRESH_HOUR):
        return cur
    try:
        res = fit(sport, _games(sport, now))
    except Exception as e:  # noqa: BLE001
        print(f"scoring {sport} failed:", e)
        res = None
    if res:
        res["date"] = ymd(now)
        save(path(sport), res)
        print(f"scoring {sport}: {res['games']} games, league avg {res['lg']}")
        return res
    return cur


def project_total(sport, g, S, R):
    """Projected total points, or None. S = scoring fit; R = spread ratings (Barttorvik for NCAAB)."""
    h, a = g["home"]["id"], g["away"]["id"]
    if sport == "ncaab":
        oe, de, tp = (R or {}).get("oe", {}), (R or {}).get("de", {}), (R or {}).get("tempo", {})
        if not all(t in oe and t in de and t in tp for t in (h, a)):
            return None
        lg_e = sum(oe.values()) / len(oe)
        lg_t = sum(tp.values()) / len(tp)
        poss = tp[h] * tp[a] / lg_t
        ph = oe[h] * de[a] / lg_e * poss / 100
        pa = oe[a] * de[h] / lg_e * poss / 100
        return ph + pa
    if not S or h not in S["off"] or a not in S["off"]:
        return None
    lg = S["lg"]
    return 2 * lg + S["off"][h] + S["off"][a] + S["def"][h] + S["def"][a]
