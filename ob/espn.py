"""ESPN: schedules, scores, odds (open/current/close), injuries."""
import re
import time
from datetime import datetime, timedelta

import requests

from . import config as C
from .util import parse_am, fnum, to_et

BASE = "https://site.api.espn.com/apis/site/v2/sports"
HEADERS = {"User-Agent": "Mozilla/5.0 (open-board)"}


def get(url, params=None, tries=3):
    for i in range(tries):
        try:
            r = requests.get(url, params=params, headers=HEADERS, timeout=25)
            if r.status_code == 200:
                return r.json()
        except (requests.RequestException, ValueError):
            pass
        time.sleep(1.5 * (i + 1))
    return None


def _line(x):
    """'-3.5' / '+3.5' / 'o206.5' / 'PK' -> float"""
    if x is None:
        return None
    s = str(x).strip().lower().lstrip("ou")
    if s in ("pk", "pick", "even"):
        return 0.0
    return fnum(s.replace("+", ""))


def parse_odds(comp):
    odds = comp.get("odds") or []
    if not odds:
        return None
    o = odds[0]
    out = {"provider": (o.get("provider") or {}).get("name")}
    ml = o.get("moneyline") or {}
    ps = o.get("pointSpread") or {}
    for side in ("home", "away"):
        m = ml.get(side) or {}
        p = ps.get(side) or {}
        out[f"ml_{side}"] = parse_am((m.get("close") or {}).get("odds"))
        out[f"ml_{side}_open"] = parse_am((m.get("open") or {}).get("odds"))
        out[f"sp_{side}"] = _line((p.get("close") or {}).get("line"))
        out[f"sp_{side}_price"] = parse_am((p.get("close") or {}).get("odds"))
        out[f"sp_{side}_open"] = _line((p.get("open") or {}).get("line"))
        out[f"sp_{side}_open_price"] = parse_am((p.get("open") or {}).get("odds"))
    tot = o.get("total") or {}
    ov, un = tot.get("over") or {}, tot.get("under") or {}
    out["tot"] = _line((ov.get("close") or {}).get("line")) or _line((un.get("close") or {}).get("line"))
    out["tot_open"] = _line((ov.get("open") or {}).get("line")) or _line((un.get("open") or {}).get("line"))
    out["tot_over_price"] = parse_am((ov.get("close") or {}).get("odds"))
    out["tot_under_price"] = parse_am((un.get("close") or {}).get("odds"))
    out["tot_over_open_price"] = parse_am((ov.get("open") or {}).get("odds"))
    out["tot_under_open_price"] = parse_am((un.get("open") or {}).get("odds"))
    if out["tot"] is None:
        out["tot"] = fnum(o.get("overUnder"))
    if out["tot"] is not None:
        out["tot_over_price"] = out["tot_over_price"] or -110
        out["tot_under_price"] = out["tot_under_price"] or -110
    # older/simpler shape fallbacks
    if out["sp_home"] is None and o.get("spread") is not None:
        out["sp_home"] = fnum(o.get("spread"))
        out["sp_away"] = -out["sp_home"] if out["sp_home"] is not None else None
    for side, key in (("home", "homeTeamOdds"), ("away", "awayTeamOdds")):
        t = o.get(key) or {}
        if out[f"ml_{side}"] is None:
            out[f"ml_{side}"] = parse_am(t.get("moneyLine"))
        if out[f"sp_{side}_price"] is None:
            out[f"sp_{side}_price"] = parse_am(t.get("spreadOdds"))
    if out["sp_home"] is not None and out["sp_away"] is None:
        out["sp_away"] = -out["sp_home"]
    if out["sp_home"] is not None:
        out["sp_home_price"] = out["sp_home_price"] or -110
        out["sp_away_price"] = out["sp_away_price"] or -110
    return out


def tv_names(comp):
    """TV networks for a game, national first (e.g. "ESPN2", "ESPN+"). Radio is skipped."""
    nat, other = [], []
    for g in comp.get("geoBroadcasts") or []:
        if ((g.get("type") or {}).get("shortName") or "TV").lower() not in ("tv", "streaming", "web"):
            continue
        name = (g.get("media") or {}).get("shortName")
        if name:
            (nat if ((g.get("market") or {}).get("type") or "").lower() == "national" else other).append(name)
    for b in comp.get("broadcasts") or []:
        for name in b.get("names") or []:
            (nat if (b.get("market") or "").lower() == "national" else other).append(name)
    out = []
    for n in nat + other:
        if n and n not in out:
            out.append(n)
    return out[:3]


def scoreboard(sport, date=None, week=None, date_to=None):
    """date = YYYY-MM-DD; with date_to, every game from date through date_to.
    ESPN rejects date ranges, so a range is fetched one day at a time (in parallel) and merged."""
    if date and date_to and date_to != date:
        from concurrent.futures import ThreadPoolExecutor
        d0, d1 = datetime.strptime(date, "%Y-%m-%d"), datetime.strptime(date_to, "%Y-%m-%d")
        days = [(d0 + timedelta(days=i)).strftime("%Y-%m-%d") for i in range((d1 - d0).days + 1)]
        with ThreadPoolExecutor(max_workers=8) as ex:
            parts = list(ex.map(lambda d: scoreboard(sport, date=d), days))
        games, seen = [], set()
        for p in parts:
            for g in p["games"]:
                if g["id"] not in seen:
                    seen.add(g["id"])
                    games.append(g)
        last = parts[-1] if parts else {}
        return {"games": games, "week": last.get("week"), "season": last.get("season"),
                "season_type": last.get("season_type")}
    cfg = C.SPORTS[sport]
    params = {"limit": 500}
    if date:
        params["dates"] = date.replace("-", "")
    if week:
        params["week"] = week
    if cfg.get("groups"):
        params["groups"] = cfg["groups"]
    data = get(f"{BASE}/{cfg['path']}/scoreboard", params) or {}
    wk = data.get("week") or {}
    season = data.get("season") or {}
    games = []
    for e in data.get("events", []):
        comp = (e.get("competitions") or [{}])[0]
        teams = {}
        for c in comp.get("competitors", []):
            t = c.get("team", {})
            teams[c.get("homeAway")] = {
                "id": str(t.get("id")), "abbr": t.get("abbreviation"), "name": t.get("name"),
                "location": t.get("location"), "display": t.get("displayName"),
                "short": t.get("shortDisplayName"), "logo": t.get("logo"),
                "score": fnum(c.get("score")), "winner": c.get("winner"),
                "leaders": sorted({(ld.get("athlete") or {}).get("displayName")
                                   for cat in (c.get("leaders") or []) for ld in (cat.get("leaders") or [])
                                   if (ld.get("athlete") or {}).get("displayName")}),
            }
        if "home" not in teams or "away" not in teams:
            continue
        st = (e.get("status") or {}).get("type", {})
        games.append({
            "id": str(e.get("id")), "sport": sport, "start": e.get("date"),
            "start_et": to_et(e.get("date")).isoformat() if e.get("date") else None,
            "state": st.get("state"), "completed": bool(st.get("completed")),
            "detail": st.get("shortDetail"), "neutral": bool(comp.get("neutralSite")),
            "home": teams["home"], "away": teams["away"], "odds": parse_odds(comp),
            "tv": tv_names(comp),
        })
    return {"games": games, "week": wk.get("number"), "season": season.get("year"),
            "season_type": season.get("type")}


def _athlete_id(ath):
    if ath.get("id"):
        return str(ath["id"])
    for l in ath.get("links") or []:
        m = re.search(r"/id/(\d+)", l.get("href") or "")
        if m:
            return m.group(1)
    return None


def injuries(sport):
    """team display name -> list of {id, name, pos, status, date} for players not fully healthy."""
    if sport not in C.INJURY_LEAGUES:
        return {}
    data = get(f"{BASE}/{C.SPORTS[sport]['path']}/injuries") or {}
    out = {}
    for team in data.get("injuries", []):
        lst = []
        for inj in team.get("injuries", []):
            status = (inj.get("status") or "").strip()
            if status.lower() in C.KEY_STATUSES:
                ath = inj.get("athlete") or {}
                lst.append({"id": _athlete_id(ath), "name": ath.get("displayName", ""),
                            "pos": (ath.get("position") or {}).get("abbreviation", ""),
                            "status": status, "date": inj.get("date"),
                            "ret": (inj.get("details") or {}).get("returnDate")})
        if lst:
            out[team.get("displayName")] = lst
    return out


def fmt_injury(p):
    return f"{p['name']}{' ' + p['pos'] if p.get('pos') else ''} ({p['status']})"
