"""NBA player values (ESPN season stats) and the injury adjustment for a game.

value  = (Game Score per game - 6) x 0.4 points, 0..cap, for players averaging 12+ minutes
share  = games he played / his team's games (the team rating already reflects the games he missed)
adjust = value x share x chance he sits (by status). "Out" only counts while the ESPN entry is fresh;
         an older "Out" is a long absence the ratings have already absorbed.
"""
import os
from datetime import timedelta

from . import config as C
from .espn import get
from .util import load, norm_name, now_et, save, to_et

STATS = "https://site.web.api.espn.com/apis/common/v3/sports/basketball/nba/statistics/byathlete"
PATH = os.path.join(C.DATA, "ratings", "nba_players.json")


def _season(now):
    return now.year + (1 if now.month >= 8 else 0)


def _cat(a, name):
    for c in a.get("categories") or []:
        if c.get("name") == name:
            return c.get("values") or []
    return []


def fetch(now):
    season = _season(now)
    names = {}
    out, page = {}, 1
    while page <= 10:
        data = get(STATS, {"limit": 200, "page": page, "season": season, "seasontype": 2, "isqualified": "false"})
        if not data:
            break
        if ((data.get("requestedSeason") or {}).get("year")) not in (season, str(season)):
            print("nba players: ESPN returned the wrong season, skipping")
            return None
        for c in data.get("categories") or []:
            names[c.get("name")] = c.get("names") or []
        for row in data.get("athletes") or []:
            a = row.get("athlete") or {}
            vals = {}
            for cat in ("general", "offensive", "defensive"):
                for k, v in zip(names.get(cat, []), _cat(row, cat)):
                    vals.setdefault(k, v)   # first occurrence = per-game average
            gp, mpg = vals.get("gamesPlayed") or 0, vals.get("avgMinutes") or 0
            if not gp:
                continue
            gs = (vals.get("avgPoints", 0) + 0.4 * vals.get("avgFieldGoalsMade", 0)
                  - 0.7 * vals.get("avgFieldGoalsAttempted", 0)
                  - 0.4 * (vals.get("avgFreeThrowsAttempted", 0) - vals.get("avgFreeThrowsMade", 0))
                  + 0.35 * vals.get("avgRebounds", 0) + vals.get("avgSteals", 0) + 0.7 * vals.get("avgAssists", 0)
                  + 0.7 * vals.get("avgBlocks", 0) - 0.4 * vals.get("avgFouls", 0) - vals.get("avgTurnovers", 0))
            value = 0.0 if mpg < C.PLAYER_MIN_MPG else max(0.0, min(C.PLAYER_VALUE_CAP, (gs - 6) * 0.4))
            out[str(a.get("id"))] = {"name": a.get("displayName"), "team": str(row.get("teamId") or a.get("teamId") or ""),
                                     "gp": int(gp), "mpg": round(mpg, 1), "gs": round(gs, 1), "value": round(value, 2)}
        pages = (data.get("pagination") or {}).get("pages", 1)
        if page >= pages:
            break
        page += 1
    if len(out) < 200:
        return None
    team_gp = {}
    for p in out.values():
        team_gp[p["team"]] = max(team_gp.get(p["team"], 0), p["gp"])
    return {"season": season, "date": now.strftime("%Y-%m-%d"), "players": out, "team_gp": team_gp}


def load_players(now):
    cur = load(PATH)
    if cur and (cur.get("date") == now.strftime("%Y-%m-%d") or now.hour < C.RATINGS_REFRESH_HOUR):
        return cur
    try:
        res = fetch(now)
    except Exception as e:  # noqa: BLE001
        print("nba players failed:", e)
        res = None
    if res:
        save(PATH, res)
        print(f"nba players: {len(res['players'])}")
        return res
    return cur


def adjustment(team_id, team_display, inj, P, now):
    """Points to subtract from a team for its listed players. Returns (points, [details])."""
    if not P:
        return 0.0, []
    players = P["players"]
    by_name = {norm_name(v["name"]): k for k, v in players.items()}
    tgp = P["team_gp"].get(str(team_id)) or 0
    total, notes = 0.0, []
    for p in inj.get(team_display, []):
        st = p["status"].lower()
        if st == "injured reserve":
            st = "out"
        pm = C.P_MISS.get(st)
        if pm is None:
            continue
        pid = p.get("id") if p.get("id") in players else by_name.get(norm_name(p["name"]))
        pl = players.get(pid)
        if not pl or pl["value"] <= 0 or not tgp:
            continue
        if st == "out":
            upd = to_et(p.get("date")) if p.get("date") else None
            if not upd or now - upd > timedelta(days=C.OUT_FRESH_DAYS):
                continue
        share = min(1.0, pl["gp"] / tgp)
        pts = pl["value"] * share * pm
        if pts < 0.15:
            continue
        total += pts
        notes.append({"name": pl["name"], "status": p["status"], "pts": round(pts, 1), "value": pl["value"],
                      "p_miss": pm})
    return total, notes
