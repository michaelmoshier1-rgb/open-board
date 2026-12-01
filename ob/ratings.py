"""
Team ratings, pulled once a day and mapped to ESPN team ids.

  NFL   nfelo "Value" (points vs. average team, neutral field)     nfeloapp.com
  NBA   ESPN BPI (points vs. average team, neutral court)          espn.com/nba/bpi
  NCAAF Sagarin PREDICTOR (+ Sagarin's own home advantage)         sagarin.com
  NCAAB Barttorvik AdjOE/AdjDE/AdjT (fallback: ESPN college BPI)    barttorvik.com
"""
import csv
import io
import os
import re

import requests

from . import config as C
from .espn import BASE, get
from .util import load, norm_name, norm_school, now_et, save

UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/124.0 Safari/537.36"}
FITT = "https://site.web.api.espn.com/apis/fitt/v3/sports"
RDIR = os.path.join(C.DATA, "ratings")

# Source spellings that don't normalize to ESPN's school names
TORVIK_ALIASES = {
    "Connecticut": "UConn", "Miami FL": "Miami", "Miami OH": "Miami (OH)", "N.C. State": "NC State",
    "Mississippi": "Ole Miss", "Louisiana Lafayette": "Louisiana", "Louisiana Monroe": "UL Monroe",
    "Texas A&M Corpus Chris": "Texas A&M-Corpus Christi", "Nebraska Omaha": "Omaha",
    "Illinois Chicago": "UIC", "Cal St. Northridge": "CSUN", "Cal St. Bakersfield": "Cal State Bakersfield",
    "Cal St. Fullerton": "Cal State Fullerton", "Arkansas Pine Bluff": "Arkansas-Pine Bluff",
    "Bethune Cookman": "Bethune-Cookman", "Gardner Webb": "Gardner-Webb", "LIU": "Long Island University",
    "USC Upstate": "South Carolina Upstate", "Tennessee Martin": "UT Martin", "Penn": "Pennsylvania",
    "UMKC": "Kansas City", "Sam Houston St.": "Sam Houston", "Southeastern Louisiana": "SE Louisiana",
    "St. Thomas": "St. Thomas-Minnesota", "FIU": "Florida International", "Grambling St.": "Grambling",
    "McNeese St.": "McNeese", "Nicholls St.": "Nicholls", "Detroit": "Detroit Mercy", "Seattle": "Seattle U",
    "Albany": "UAlbany", "Hawaii": "Hawai'i", "Queens": "Queens University", "UTSA": "UTSA",
    "Massachusetts": "UMass", "Mount St. Mary's": "Mount St. Mary's", "Saint Francis": "Saint Francis",
    "Loyola MD": "Loyola Maryland", "Central Connecticut": "Central Connecticut", "UMass Lowell": "UMass Lowell",
    "Southern Miss": "Southern Miss", "Louisiana Tech": "Louisiana Tech", "Kansas City": "Kansas City",
    "IU Indy": "IU Indianapolis", "Charleston": "Charleston", "SIUE": "SIU Edwardsville",
}
SAGARIN_ALIASES = {
    "Miami-Florida": "Miami", "Miami-Ohio": "Miami (OH)", "Mississippi": "Ole Miss",
    "Southern California": "USC", "Central Florida": "UCF", "Brigham Young": "BYU", "Louisiana State": "LSU",
    "Texas Christian": "TCU", "Southern Methodist": "SMU", "Alabama-Birmingham": "UAB",
    "Nevada-Las Vegas": "UNLV", "UNLV": "UNLV", "Texas-El Paso": "UTEP", "Texas-San Antonio": "UTSA",
    "Florida International": "Florida International", "Massachusetts": "UMass", "Connecticut": "UConn",
    "Louisiana-Monroe": "UL Monroe", "Louisiana-Lafayette": "Louisiana", "Hawaii": "Hawai'i",
    "San Jose State": "San Jose State", "Middle Tennessee State": "Middle Tennessee",
    "Appalachian State": "App State", "Sam Houston State": "Sam Houston", "North Carolina State": "NC State",
    "Southern Mississippi": "Southern Miss", "Florida Atlantic": "Florida Atlantic",
    "Bowling Green": "Bowling Green", "Kent State": "Kent State", "Pittsburgh": "Pittsburgh",
}


def _http(url, **kw):
    try:
        r = requests.get(url, headers=UA, timeout=30, **kw)
        if r.status_code == 200:
            return r
    except requests.RequestException:
        pass
    return None


def espn_teams(sport):
    data = get(f"{BASE}/{C.SPORTS[sport]['path']}/teams", {"limit": 1000}) or {}
    out = []
    for lg in (data.get("sports") or [{}])[0].get("leagues", []):
        for t in lg.get("teams", []):
            t = t.get("team", {})
            out.append({"id": str(t.get("id")), "abbr": t.get("abbreviation"), "name": t.get("name"),
                        "location": t.get("location"), "display": t.get("displayName"),
                        "short": t.get("shortDisplayName")})
    return out


def college_index(teams):
    idx, dup = {}, set()
    for t in teams:
        keys = {norm_school(t["location"]), norm_school(t["short"]), norm_school(t["display"])}
        if t.get("display") and t.get("name") and t["display"].endswith(t["name"]):
            keys.add(norm_school(t["display"][: -len(t["name"])]))
        for k in keys:
            if not k:
                continue
            if k in idx and idx[k] != t["id"]:
                dup.add(k)
            idx[k] = t["id"]
    for k in dup:
        idx.pop(k, None)
    return idx


def browser_rows(url, wait="table tr td"):
    """Rendered table rows via headless Chromium (only for JS-built pages)."""
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page(user_agent=UA["User-Agent"])
        pg.goto(url, wait_until="domcontentloaded", timeout=60000)
        pg.wait_for_selector(wait, timeout=45000)
        pg.wait_for_timeout(1500)
        rows = pg.eval_on_selector_all(
            "table tr",
            """rs => rs.map(r => Array.from(r.querySelectorAll('td')).map(td => {
                 const t = (td.innerText || '').trim();
                 const img = td.querySelector('img');
                 return t || (img ? (img.alt || '') + '|' + (img.src || '') : '');
               }))""")
        b.close()
    return [r for r in rows if r]


# ---------------- per-source ----------------
def fitt_powerindex(sport_path):
    """ESPN BPI/FPI: {espn_id: rating}."""
    out, page = {}, 1
    while page <= 20:
        data = get(f"{FITT}/{sport_path}/powerindex", {"region": "us", "lang": "en", "limit": 50, "page": page})
        if not data:
            break
        for t in data.get("teams", []):
            cats = t.get("categories") or []
            if not cats or not cats[0].get("values"):
                continue
            v = cats[0]["values"][0]
            if v is not None:
                out[str(t["team"]["id"])] = float(v)
        pages = (data.get("pagination") or {}).get("pages", 1)
        if page >= pages:
            break
        page += 1
    return out


def nba():
    r = fitt_powerindex("basketball/nba")
    return {"source": "ESPN BPI", "ratings": r} if len(r) >= 28 else None


def ncaab():
    bpi = fitt_powerindex("basketball/mens-college-basketball")
    res = {"source": "Barttorvik", "ratings": {}, "tempo": {}, "oe": {}, "de": {}, "fallback": bpi, "unmatched": []}
    year = now_et().year + (1 if now_et().month >= 7 else 0)
    r = _http(f"https://barttorvik.com/{year}_team_results.csv")
    if r is None or "adjoe" not in r.text[:500]:
        if len(bpi) > 300:
            return {"source": "ESPN BPI (Barttorvik unavailable)", "ratings": bpi, "tempo": {},
                    "fallback": {}, "unmatched": []}
        return None
    rows = list(csv.reader(io.StringIO(r.text)))
    head = [h.strip().lower() for h in rows[0]]
    it, ioe, ide, iat = head.index("team"), head.index("adjoe"), head.index("adjde"), head.index("adjt")
    idx = college_index(espn_teams("ncaab"))
    for row in rows[1:]:
        if len(row) <= iat:
            continue
        name = row[it].strip()
        tid = idx.get(norm_school(TORVIK_ALIASES.get(name, name)))
        if not tid:
            res["unmatched"].append(name)
            continue
        try:
            res["ratings"][tid] = float(row[ioe]) - float(row[ide])   # AdjEM per 100 possessions
            res["tempo"][tid] = float(row[iat])
            res["oe"][tid], res["de"][tid] = float(row[ioe]), float(row[ide])
        except ValueError:
            continue
    return res if len(res["ratings"]) > 250 else ({"source": "ESPN BPI", "ratings": bpi, "tempo": {},
                                                    "fallback": {}, "unmatched": []} if len(bpi) > 300 else None)


SAG_LINE = re.compile(
    r"^\s*\d+\s+(.+?)\s+(A|AA)\s+=\s*(-?[\d.]+)\s+\d+\s+\d+\s+-?[\d.]+\(\s*\d+\)\s+\d+\s+\d+\s+\|"
    r"\s+\d+\s+\d+\s+\|\s+(-?[\d.]+)\s+\d+\s+\|")


def ncaaf():
    fpi = fitt_powerindex("football/college-football")
    r = _http("http://sagarin.com/sports/cfsend.htm")
    if r is None:
        return {"source": "ESPN FPI (Sagarin unavailable)", "ratings": fpi, "fallback": {}, "unmatched": []} \
            if len(fpi) > 100 else None
    text = re.sub(r"<[^>]+>", "", r.text)
    m = re.search(r"HOME ADVANTAGE=\[\s*(-?[\d.]+)\]", text)
    hfa = float(m.group(1)) if m else C.SPORTS["ncaaf"]["hfa"]
    idx = college_index(espn_teams("ncaaf"))
    res = {"source": "Sagarin", "ratings": {}, "hfa": hfa, "fallback": fpi, "unmatched": []}
    for line in text.splitlines():
        mm = SAG_LINE.match(line)
        if not mm:
            continue
        name = mm.group(1).strip()
        tid = idx.get(norm_school(SAGARIN_ALIASES.get(name, name)))
        if not tid:
            res["unmatched"].append(name)
            continue
        res["ratings"][tid] = float(mm.group(4))  # PREDICTOR
    return res if len(res["ratings"]) > 100 else None


def nfl():
    teams = espn_teams("nfl")
    by_nick = {norm_name(t["name"]): t["id"] for t in teams}
    rows = []
    r = _http("https://www.nfeloapp.com/nfl-power-ratings/")
    if r is not None:
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(r.text, "html.parser")
        for tr in soup.select("table tr"):
            tds = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
            if tds:
                rows.append(tds)
    if sum(1 for x in rows if len(x) > 5) < 30:
        try:
            rows = browser_rows("https://www.nfeloapp.com/nfl-power-ratings/")
        except Exception as e:  # noqa: BLE001
            print("nfelo browser fetch failed:", e)
    out = {}
    for tds in rows:
        if len(tds) < 6:
            continue
        team_txt = re.sub(r"\s*\d+-\d+(-\d+)?\s*$", "", tds[1].split("|")[0]).replace(" logo", "").strip()
        nick = norm_name(team_txt.split("\n")[0])
        tid = by_nick.get(nick) or next((v for k, v in by_nick.items() if k and k in nick), None)
        try:
            val = float(tds[4].replace("+", ""))
        except ValueError:
            continue
        if tid:
            out[tid] = val
    return {"source": "nfelo", "ratings": out} if len(out) >= 30 else None


FETCHERS = {"nba": nba, "ncaab": ncaab, "ncaaf": ncaaf, "nfl": nfl}


def path(sport):
    return os.path.join(RDIR, f"{sport}.json")


def needs_refresh(sport, now):
    cur = load(path(sport))
    if not cur:
        return True
    return cur.get("date") != now.strftime("%Y-%m-%d") and now.hour >= C.RATINGS_REFRESH_HOUR


def refresh(sport, now):
    try:
        res = FETCHERS[sport]()
    except Exception as e:  # noqa: BLE001
        print(f"ratings {sport} failed: {e}")
        res = None
    if res:
        res["date"] = now.strftime("%Y-%m-%d")
        res["fetched"] = now.isoformat()
        save(path(sport), res)
        print(f"ratings {sport}: {res['source']} - {len(res['ratings'])} teams"
              + (f", {len(res.get('unmatched', []))} unmatched" if res.get("unmatched") else ""))
    return load(path(sport))
