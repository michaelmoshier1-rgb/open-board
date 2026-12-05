"""Entry point - run every 15 minutes."""
import os
import sys
import traceback
from datetime import datetime, timedelta

from . import bets, calib, config as C, espn, players, ratings, rest, scoring, site
from .model import predict, value
from .util import load, now_et, save, to_et, ymd

STATE = os.path.join(C.DATA, "state.json")


def log(*a):
    print(f"[{now_et().strftime('%H:%M:%S')}]", *a, flush=True)


def slate_date(now):
    return ymd(now - timedelta(days=1)) if now.hour < C.SLATE_ROLLOVER_HOUR else ymd(now)


def plus(d, n):
    return ymd(datetime.strptime(d, "%Y-%m-%d") + timedelta(days=n))


def has_line(market, odds):
    odds = odds or {}
    return odds.get("sp_home") is not None if market == "spread" else odds.get("tot") is not None


def opener_odds(odds):
    """ESPN's published opening numbers in place of the current ones (launch-day backfill)."""
    o = dict(odds or {})
    if o.get("sp_home_open") is not None:
        o["sp_home"], o["sp_away"] = o["sp_home_open"], -o["sp_home_open"]
        o["sp_home_price"] = o.get("sp_home_open_price") or -110
        o["sp_away_price"] = o.get("sp_away_open_price") or -110
    else:
        o["sp_home"] = None
    if o.get("tot_open") is not None:
        o["tot"] = o["tot_open"]
        o["tot_over_price"] = o.get("tot_over_open_price") or -110
        o["tot_under_price"] = o.get("tot_under_open_price") or -110
    else:
        o["tot"] = None
    return o


def price_row(sport, g, R, S, inj, P, hist, w, tw, now, odds=None):
    cfg = C.SPORTS[sport]
    adj = {"rest": rest.adjust(sport, g, hist)}
    if cfg.get("players"):
        adj["inj_home"] = players.adjustment(g["home"]["id"], g["home"]["display"], inj, P, now)
        adj["inj_away"] = players.adjustment(g["away"]["id"], g["away"]["display"], inj, P, now)
    total = scoring.project_total(sport, g, S, R)
    pred = predict(sport, g, R, adj, total)
    gg = dict(g, odds=odds) if odds is not None else g
    val = value(sport, gg, pred, w, tw)
    row = {k: g[k] for k in ("id", "start_et", "state", "completed", "detail", "neutral", "home", "away")}
    row["odds"] = gg["odds"]
    row.update(pred)
    row.update(val)
    return row


def main():
    now = now_et()
    slate = slate_date(now)
    state = load(STATE, {})
    state.setdefault("first_run", now.isoformat())
    state.setdefault("launch_date", slate)
    first_run = to_et(state["first_run"])
    boards, meta = {}, {}

    rescored = bets.rescore_locks({sp: calib.weight(sp, "spread")[0] for sp in C.ORDER})
    if rescored:   # results charts restart from the re-scored bets
        for f in [os.path.join(C.DATA, "confidence.json"), os.path.join(C.DATA, "clv_intraday", f"{slate}.json")]:
            if os.path.exists(f):
                os.remove(f)
        log(f"re-scored placed bets under rules v{C.RULES_VERSION}: {len(rescored)} lock files")

    for sport in C.ORDER:
        cfg = C.SPORTS[sport]
        R = ratings.refresh(sport, now) if ratings.needs_refresh(sport, now) else load(ratings.path(sport))
        S = scoring.load_scoring(sport, now)
        back = 14 if cfg["lock"] == "sunday" else 3
        end = plus(slate, cfg["window_days"] - 1)
        allg = espn.scoreboard(sport, date=plus(slate, -back), date_to=end)["games"]
        by_id = {g["id"]: g for g in allg}
        tvmap = load(os.path.join(C.DATA, "tv.json"), {})          # game -> TV networks, for the bet log
        for g in allg:
            if g.get("tv"):
                tvmap[f"{sport}|{g['id']}"] = {"tv": g["tv"], "d": (g.get("start_et") or "")[:10]}
        cut = plus(slate, -45)
        save(os.path.join(C.DATA, "tv.json"), {k: v for k, v in tvmap.items() if (v.get("d") or "9999") >= cut})
        games = [g for g in allg if g.get("start_et") and ymd(to_et(g["start_et"])) >= slate]
        inj = espn.injuries(sport)
        P = players.load_players(now) if cfg.get("players") else None
        hist = rest.History(sport, allg)
        w, w_src, _ = calib.weight(sport, "spread")
        tw, tw_src, _ = calib.weight(sport, "total")
        rows = []
        n_locked = 0
        for g in games:
            r = price_row(sport, g, R, S, inj, P, hist, w, tw, now)
            r["lock_at"] = bets.lock_time(sport, g["start_et"]).isoformat()
            if g["state"] != "pre":
                r["gold"] = r["tgold"] = False
            date = ymd(to_et(g["start_et"]))
            done = bets.decided(sport, date).get(g["id"], {})
            lt = bets.lock_time(sport, g["start_et"])
            for market in C.MARKETS:
                if market in done:
                    continue
                if lt < first_run:
                    # opener came before the board launched (launch-day basketball, launch-week football):
                    # bet ESPN's published opening line instead (even if the game has already started)
                    oo = opener_odds(g.get("odds"))
                    if not has_line(market, oo):
                        continue
                    ro = price_row(sport, g, R, S, inj, P, hist, w, tw, now, odds=oo)
                    if (market == "spread" and not ro.get("model")) or \
                            (market == "total" and ro.get("model_total") is None):
                        continue
                    bets.lock_market(sport, ro, market, now, late=False, opener=True)
                    n_locked += 1
                    continue
                if g["state"] != "pre" or now < lt or to_et(g["start_et"]) <= now or not has_line(market, g.get("odds")):
                    continue
                if (market == "spread" and not r.get("model")) or (market == "total" and r.get("model_total") is None):
                    continue
                bets.lock_market(sport, r, market, now, late=now - lt > timedelta(hours=2))
                n_locked += 1
            rows.append(r)
        rows.sort(key=lambda r: (r["start_et"] or "", r["id"]))
        if n_locked:
            log(f"{sport}: locked {n_locked} markets")

        # closing lines + grading
        bets.regrade_clv(sport, [b for b in bets.all_bets() if b["sport"] == sport])
        grades = load(os.path.join(bets.GRADES, f"{sport}.json"), {})
        open_bets = [b for b in bets.all_bets() if b["sport"] == sport and b["id"] not in grades]
        lookup = dict(by_id)
        fetched = set()
        for b in open_bets:
            if str(b["game"]) not in lookup and b["date"] not in fetched:
                st = to_et(b["start_et"])
                if st and st > now + timedelta(hours=1):
                    continue
                fetched.add(b["date"])
                lookup.update({g["id"]: g for g in espn.scoreboard(sport, date=b["date"])["games"]})
        if open_bets:
            bets.update_closes(sport, open_bets, lookup)
            bets.grade(sport, open_bets, lookup)
        calib.update(sport, lookup)

        # lock annotations for the board
        locks = bets.all_locks(sport)
        grades = load(os.path.join(bets.GRADES, f"{sport}.json"), {})
        closes = load(os.path.join(bets.CLOSES, f"{sport}.json"), {})
        for r in rows:
            recs = locks.get(r["id"]) or {}
            r["locked"] = {}
            for market in C.MARKETS:
                rec = recs.get(market)
                if not rec:
                    continue
                L = {"at": rec["locked_at"], "late": rec.get("late"), "opener": rec.get("opener"),
                     "snap": rec.get("snap"), "reason": rec.get("reason")}
                b = rec.get("bet")
                if b:
                    L.update(side=b["side"], team=b["team"], line=b["line"], price=b["price"], edge=b["edge"],
                             result=grades.get(b["id"], {}).get("result", "pending"),
                             clv=(closes.get(b["id"]) or {}).get("clv"))
                r["locked"][market] = L
        boards[sport] = rows
        cal = {m: calib.stats(sport, m) for m in C.MARKETS}
        meta[sport] = {"ratings_source": (R or {}).get("source"), "ratings_date": (R or {}).get("date"),
                       "games": len(rows),
                       "gold": sum((bool(r["gold"]) and "spread" not in r["locked"]) +
                                   (bool(r["tgold"]) and "total" not in r["locked"]) for r in rows),
                       "flags": sum(bool(r.get("flag")) + bool(r.get("tflag")) for r in rows),
                       "w": round(w, 3), "w_src": w_src, "tw": round(tw, 3), "tw_src": tw_src,
                       "calib": cal, "lock": cfg["lock"], "lock_hour": cfg["lock_hour"],
                       "players": (P or {}).get("date") if cfg.get("players") else None}
        log(f"{sport}: {len(rows)} games, {meta[sport]['gold']} gold, w={w:.2f}/{tw:.2f}, "
            f"{meta[sport]['flags']} flagged ({meta[sport]['ratings_source']})")

    state["last_run"] = now.isoformat()
    save(STATE, state)
    site.build(now, slate, boards, meta)
    log("done")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        traceback.print_exc()
        sys.exit(1)
