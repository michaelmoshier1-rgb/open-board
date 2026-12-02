"""Per-game locks at the opener (write-once), closing lines + CLV, grading (write-once)."""
import glob
import os
from datetime import datetime, timedelta

from . import config as C
from .util import ET, am_to_dec, am_to_prob, devig, load, norm_cdf, norm_ppf, now_et, save, to_et, ymd

LOCKS = os.path.join(C.DATA, "locks")
CLOSES = os.path.join(C.DATA, "closes")
GRADES = os.path.join(C.DATA, "grades")


def lock_time(sport, start_et):
    """When this game's opener is taken (ET)."""
    cfg = C.SPORTS[sport]
    st = to_et(start_et)
    day = datetime(st.year, st.month, st.day, tzinfo=ET)
    if cfg["lock"] == "night":
        back = 1
    elif cfg["lock"] == "day":
        back = 0
    else:  # the Sunday before this game's week (Tue..Mon weeks): Mon 8, Tue 2, ... Sat 6, Sun 7
        since_sun = (st.weekday() + 1) % 7
        back = since_sun if since_sun >= 2 else since_sun + 7
    return (day - timedelta(days=back)).replace(hour=cfg["lock_hour"])


def lock_path(sport, date):
    return os.path.join(LOCKS, sport, f"{date}.json")


def decided(sport, date):
    """game id -> {"spread": rec, "total": rec} for markets already locked."""
    return (load(lock_path(sport, date)) or {}).get("games", {})


def lock_market(sport, r, market, now, late, opener=False):
    """Freeze one market (spread or total) of one game at its opener. Never rewritten."""
    date = ymd(to_et(r["start_et"]))
    path = lock_path(sport, date)
    doc = load(path, {"sport": sport, "date": date, "games": {}, "rules": C.RULES_VERSION})
    g = doc["games"].setdefault(r["id"], {})
    if market in g:
        return g[market]
    o = r.get("odds") or {}
    if market == "spread":
        snap = {"line": o.get("sp_home"), "model": r.get("model_line_home"), "fair": r.get("fair_line_home"),
                "w": r.get("w")}
        gold, sides, best, flag = r["gold"], r["sides"], r["best"], r.get("flag")
    else:
        snap = {"line": o.get("tot"), "model": r.get("model_total"), "fair": r.get("fair_total"), "w": r.get("tw")}
        gold, sides, best, flag = r["tgold"], r["tsides"], r["tbest"], r.get("tflag")
    rec = {"locked_at": now.isoformat(timespec="minutes"), "late": late, "snap": snap, "bet": None}
    if opener:
        rec["opener"] = True   # launch day: ESPN's published opening line, not our lock time
    if gold:
        s = sides[best]
        if market == "spread":
            team = r["home"] if best == "home" else r["away"]
            opp = r["away"] if best == "home" else r["home"]
            label = team["abbr"]
            ml, fl = snap["model"], snap["fair"]
            model_line = None if ml is None else (ml if best == "home" else -ml)
            fair_line = None if fl is None else (fl if best == "home" else -fl)
        else:
            team, opp, label = r["home"], r["away"], ("Over" if best == "over" else "Under")
            model_line, fair_line = snap["model"], snap["fair"]
        rec["bet"] = {
            "id": f"{sport}|{r['id']}|{'sp' if market == 'spread' else 'tot'}", "sport": sport, "game": r["id"],
            "date": date, "start_et": r["start_et"], "matchup": f"{r['away']['abbr']} @ {r['home']['abbr']}",
            "kind": market, "side": best, "team": label,
            "team_name": team["display"] if market == "spread" else f"{r['away']['abbr']} @ {r['home']['abbr']}",
            "opp": opp["abbr"], "line": s["line"], "price": s["price"],
            "p_model": round(s["p"], 4), "edge": round(s["edge"], 4), "w": snap["w"],
            "model_line": model_line, "fair_line": fair_line,
            "units": C.UNIT, "locked_at": now.isoformat(), "late": late, "opener": opener,
        }
    elif flag:
        rec["reason"] = "flag"
    g[market] = rec
    save(path, doc)
    return rec


def all_bets():
    out = []
    for path in sorted(glob.glob(os.path.join(LOCKS, "*", "*.json"))):
        for g in ((load(path) or {}).get("games") or {}).values():
            for m in C.MARKETS:
                if (g.get(m) or {}).get("bet"):
                    out.append(g[m]["bet"])
    return out


def all_locks(sport):
    out = {}
    for path in sorted(glob.glob(os.path.join(LOCKS, sport, "*.json"))):
        out.update(((load(path) or {}).get("games") or {}))
    return out


def _side_odds(bet, odds):
    if bet["kind"] == "total":
        o = "under" if bet["side"] == "over" else "over"
        if odds.get("tot") is None:
            return None, None, None
        return odds["tot"], odds.get(f"tot_{bet['side']}_price") or -110, odds.get(f"tot_{o}_price") or -110
    s, o = bet["side"], ("away" if bet["side"] == "home" else "home")
    return odds.get(f"sp_{s}"), odds.get(f"sp_{s}_price") or -110, odds.get(f"sp_{o}_price") or -110


def clv(bet, close):
    line_c, pc, po = close["line"], close["price"], close["other"]
    if pc is None or po is None:
        return None
    if line_c is None:
        return None
    q, _ = devig(am_to_prob(pc), am_to_prob(po))   # no-vig closing probability of our side (book's cut removed)
    if q is None:
        return None
    if bet["kind"] == "spread":
        sig = C.SPORTS[bet["sport"]]["sigma"]
        move = bet["line"] - line_c                     # + = we got a better number than the close
    else:
        sig = C.SPORTS[bet["sport"]]["tsigma"]
        move = (line_c - bet["line"]) if bet["side"] == "over" else (bet["line"] - line_c)
    q = norm_cdf(norm_ppf(q) + move / sig)         # closing probability moved onto our number
    be = am_to_prob(bet["price"])
    return {"q_close": round(q, 4), "clv": round(q - be, 4), "line_move": move,
            "clv_ev": round(q * (am_to_dec(bet["price"]) - 1) - (1 - q), 4), "nv": 1}


def regrade_clv(sport, bets):
    """One-time fix for closes saved before CLV was no-vig: redo their CLV from the stored line and both prices."""
    path = os.path.join(CLOSES, f"{sport}.json")
    closes = load(path, {})
    changed = False
    for b in bets:
        cur = closes.get(b["id"])
        if not cur or cur.get("nv") or cur.get("price") is None or cur.get("other") is None:
            continue
        c = clv(b, cur)
        if c:
            closes[b["id"]] = dict(cur, **c)
            changed = True
    if changed:
        save(path, closes)


def update_closes(sport, bets, games_by_id):
    path = os.path.join(CLOSES, f"{sport}.json")
    closes = load(path, {})
    changed = False
    for b in bets:
        cur = closes.get(b["id"])
        if cur and cur.get("final"):
            if not cur.get("nv") and cur.get("price") is not None:   # one-time re-grade of old with-vig CLV
                c = clv(b, cur)
                if c:
                    closes[b["id"]] = dict(cur, **c)
                    changed = True
            continue
        g = games_by_id.get(str(b["game"]))
        if not g:
            continue
        if g["state"] != "pre" and cur:
            closes[b["id"]] = dict(cur, final=True)
            changed = True
            continue
        if not g.get("odds"):
            continue
        line, price, other = _side_odds(b, g["odds"])
        if price is None:
            continue
        rec = {"line": line, "price": price, "other": other, "final": g["state"] != "pre"}
        c = clv(b, rec)
        if c:
            rec.update(c)
        if rec != cur:
            closes[b["id"]] = rec
            changed = True
    if changed:
        save(path, closes)
    return closes


def grade(sport, bets, games_by_id):
    path = os.path.join(GRADES, f"{sport}.json")
    grades = load(path, {})
    changed = False
    for b in bets:
        if b["id"] in grades:
            continue
        g = games_by_id.get(str(b["game"]))
        if not g or not g["completed"]:
            continue
        hs, as_ = g["home"]["score"], g["away"]["score"]
        if hs is None or as_ is None:
            continue
        if b["kind"] == "total":
            m = (hs + as_ - b["line"]) * (1 if b["side"] == "over" else -1)
        else:
            m = ((hs - as_) if b["side"] == "home" else (as_ - hs)) + b["line"]
        res = "push" if m == 0 else ("win" if m > 0 else "loss")
        profit = {"win": round(b["units"] * (am_to_dec(b["price"]) - 1), 4), "loss": -b["units"], "push": 0.0}[res]
        grades[b["id"]] = {"result": res, "profit": profit,
                           "final": f"{g['away']['abbr']} {int(as_)} - {g['home']['abbr']} {int(hs)}",
                           "graded_at": now_et().isoformat(timespec="minutes")}
        changed = True
    if changed:
        save(path, grades)
    return grades


def rescore_locks(weights):
    """When the bet rules change (RULES_VERSION), re-score every placed bet once: spreads with the new
    trust weight and cutoff at the line and price they were placed at; totals dropped while BET_TOTALS
    is off. Dropped bets move to "dropped_bet" (kept for the record, out of results). Returns changed files."""
    changed = []
    for path in sorted(glob.glob(os.path.join(LOCKS, "*", "*.json"))):
        doc = load(path) or {}
        if doc.get("rules", 1) >= C.RULES_VERSION:
            continue
        sport = doc.get("sport") or os.path.basename(os.path.dirname(path))
        cfg = C.SPORTS[sport]
        for g in (doc.get("games") or {}).values():
            for market in C.MARKETS:
                rec = g.get(market) or {}
                b = rec.get("bet")
                if not b:
                    continue
                keep = False
                if market == "spread" and b.get("price") is not None:
                    s = rec.get("snap") or {}
                    if s.get("line") is not None and s.get("model") is not None \
                            and abs(s["model"] - s["line"]) <= cfg["flag"]:   # bigger gaps = likely news: no bet
                        w = weights.get(sport, cfg["w"])
                        fair = s["line"] + w * (s["model"] - s["line"])       # home line
                        p_home = norm_cdf((s["line"] - fair) / cfg["sigma"])
                        p = p_home if b["side"] == "home" else 1 - p_home
                        edge = p - am_to_prob(b["price"])
                        keep = edge >= C.EDGE_THRESHOLD and C.MIN_ODDS <= b["price"] <= C.MAX_ODDS
                        if keep:
                            b.update(p_model=round(p, 4), edge=round(edge, 4), w=w,
                                     fair_line=round(fair if b["side"] == "home" else -fair, 1),
                                     rescored=C.RULES_VERSION)
                elif market == "total" and C.BET_TOTALS:
                    keep = True
                if not keep:
                    rec["dropped_bet"] = dict(b, dropped_reason="rules v%d" % C.RULES_VERSION)
                    rec["bet"] = None
        doc["rules"] = C.RULES_VERSION
        save(path, doc)
        changed.append(path)
    return changed
