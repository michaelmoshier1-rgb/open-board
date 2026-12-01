"""Rest and travel from each team's previous game (ESPN schedules)."""
from datetime import datetime

from . import config as C
from .util import to_et, ymd


class History:
    """Caches each team's game dates over a window before the games we're pricing."""

    def __init__(self, sport, games):
        """games = every game from a couple of weeks (football) or days before through the window."""
        self.sport = sport
        self.dates = {}   # team id -> set of ET dates (YYYY-MM-DD) with a game
        for g in games:
            d = ymd(to_et(g["start_et"])) if g.get("start_et") else None
            if not d:
                continue
            for side in ("home", "away"):
                self.dates.setdefault(g[side]["id"], set()).add(d)

    def days_off(self, team_id, game_date):
        """Full days since the team's previous game (0 = back-to-back). None if unknown."""
        prev = [d for d in self.dates.get(team_id, ()) if d < game_date]
        if not prev:
            return None
        return (datetime.strptime(game_date, "%Y-%m-%d") - datetime.strptime(max(prev), "%Y-%m-%d")).days - 1


def adjust(sport, g, hist):
    """(home-perspective points adjustment, notes)."""
    r = C.SPORTS[sport].get("rest") or {}
    if not r or not hist or not g.get("start_et"):
        return 0.0, []
    st = to_et(g["start_et"])
    d = ymd(st)
    adj, notes = 0.0, []
    for side, sign in (("home", 1), ("away", -1)):
        t = g[side]
        off = hist.days_off(t["id"], d)
        if off is None:
            continue
        v, why = 0.0, None
        if sport == "nba":
            if off == 0 and "b2b" in r:
                v, why = r["b2b"], "back-to-back"
            elif off >= 2 and "rested" in r:
                v, why = r["rested"], f"{off} days rest"
        elif sport == "nfl":
            if off >= 12:
                v, why = r.get("bye", 0), "off a bye"
            elif off <= 4:
                v, why = r.get("short", 0), "short week"
        if v:
            adj += sign * v
            notes.append({"team": t["abbr"], "why": why, "v": v})
    if sport == "nfl" and not g.get("neutral") and st.hour < 14 and g["away"]["abbr"] in C.NFL_WEST \
            and g["home"]["abbr"] not in C.NFL_WEST:
        v = r.get("west_early", 0)
        if v:
            adj -= v
            notes.append({"team": g["away"]["abbr"], "why": "West Coast team, early kickoff", "v": v})
    return adj, notes
