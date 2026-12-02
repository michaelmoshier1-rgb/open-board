"""Open Board settings - every number the model uses lives here."""
import os

EDGE_THRESHOLD = 0.03      # gold = blended cover/win probability minus price break-even >= 3%
BET_TOTALS = False         # totals are still locked and tracked (market agreement) but not bet until they prove out
RULES_VERSION = 3          # bump when the bet rules change: placed bets are re-scored once; ones that no longer qualify are dropped
SLATE_ROLLOVER_HOUR = 6    # before 6am ET the board still shows last night's games as "today"
RATINGS_REFRESH_HOUR = 7   # ratings re-pulled once a day at the first run after 7am ET
MIN_ODDS, MAX_ODDS = -150, 300
UNIT = 1.0

# ---- When each game locks (ET) ----
#   "night"  = the night before game day at lock_hour (NCAAB openers post the evening before)
#   "day"    = game day at lock_hour (NBA: after the morning injury news, lines still near the opener)
#   "sunday" = the Sunday before that game's week at lock_hour (Mon games -> 8 days before, Sat -> 6)
# A game locks at the first run at/after its lock time that has a line. If no line exists yet,
# it locks at the first run that has one (and is marked "late"). Locks never change afterwards.

# ---- Model ----
# Spreads and over/unders only (no moneylines).
#   hfa       home edge in points; 0 at neutral sites
#   hfa_team  extra home edge for specific teams (abbr -> points), e.g. altitude
#   sigma     SD of final margin vs. prediction (turns points into cover probability)
#   w         how much of the model-vs-opener gap we trust (0 = pure market, 1 = pure model).
#             Replaced automatically by the measured value once `calib_min` games have closed.
#   flag      model vs. market gap that suggests news the model doesn't know -> no bet
#   rest      points added for rest: b2b = played yesterday; bye = 12+ days off (NFL)
#   tsigma / tw / tflag   the same three settings for over/unders
#   tshrink   games of league-average scoring blended into each team's scoring averages
#   players   NBA only: adjust for injured / questionable players using their box-score value
SPORTS = {
    "nfl":   {"label": "NFL", "path": "football/nfl", "hfa": 1.5, "hfa_team": {},
              "sigma": 13.5, "w": 0.35, "flag": 6.0, "groups": None, "source": "nfelo",
              "lock": "sunday", "lock_hour": 21, "window_days": 9,
              "rest": {"bye": 0.6, "short": -0.5, "west_early": -0.8},
              "tsigma": 13.0, "tw": 0.35, "tflag": 7.0, "tshrink": 3},
    "nba":   {"label": "NBA", "path": "basketball/nba", "hfa": 2.0,
              "hfa_team": {"DEN": 1.0, "UTAH": 0.5}, "sigma": 12.0, "w": 0.35, "flag": 4.0, "groups": None,
              "source": "ESPN BPI", "lock": "day", "lock_hour": 10, "window_days": 2,
              "rest": {"b2b": -1.5, "rested": 0.3}, "players": True,
              "tsigma": 18.0, "tw": 0.35, "tflag": 10.0, "tshrink": 5},
    "ncaaf": {"label": "NCAAF", "path": "football/college-football", "hfa": 2.5,
              "hfa_team": {}, "sigma": 15.0, "w": 0.35, "flag": 12.0, "groups": 80, "source": "Sagarin",
              "lock": "sunday", "lock_hour": 15, "window_days": 9, "rest": {},
              "tsigma": 16.0, "tw": 0.35, "tflag": 12.0, "tshrink": 3},
    "ncaab": {"label": "NCAAB", "path": "basketball/mens-college-basketball",
              "hfa": 3.0, "hfa_team": {}, "sigma": 10.5, "w": 0.35, "flag": 8.0, "groups": 50,
              "source": "Barttorvik", "lock": "night", "lock_hour": 23, "window_days": 2, "rest": {},
              "tsigma": 15.0, "tw": 0.35, "tflag": 10.0, "tshrink": 5},
}
ORDER = ["nfl", "nba", "ncaaf", "ncaab"]
MARKETS = ["spread", "total"]
INJURY_LEAGUES = {"nfl", "nba"}

# Market-agreement calibration (measured separately for spreads and totals)
CALIB_MIN = 150            # closed games needed before the measured weight replaces `w` / `tw`
W_CLAMP = (0.15, 0.75)

# NBA player adjustments
# value = (Game Score per game - 6) x 0.4 points, capped; scaled by the share of team games he played
# (the team rating already reflects the games he missed). Chance he sits by injury status:
P_MISS = {"out": 1.0, "doubtful": 0.8, "questionable": 0.5, "day-to-day": 0.35}
PLAYER_MIN_MPG = 12
PLAYER_VALUE_CAP = 8.0
# An "Out" player whose ESPN entry hasn't been updated in this many days is treated as a long
# absence the ratings already carry (no adjustment). Uncertain statuses always count.
OUT_FRESH_DAYS = 3

# NFL teams in the Pacific time zone (for 1pm ET kickoffs in the East)
NFL_WEST = {"SEA", "SF", "LAR", "LAC", "LV"}

# Bets removed from results (kept in the lock files for the record)
VOID_BETS = {}

KEY_STATUSES = ("out", "doubtful", "questionable", "day-to-day", "injured reserve")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
DOCS = os.path.join(ROOT, "docs")
