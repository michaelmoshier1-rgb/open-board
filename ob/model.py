"""Ratings + adjustments -> raw model spread and total, blended with the market -> fair lines -> value."""
from . import config as C
from .util import am_to_dec, am_to_prob, norm_cdf


def _rating(tid, R):
    if tid in R.get("ratings", {}):
        return R["ratings"][tid], R.get("tempo", {}).get(tid), "primary"
    if tid in R.get("fallback", {}):
        return R["fallback"][tid], None, "fallback"
    return None, None, None


def predict(sport, g, R, adj=None, total=None):
    """adj = {"rest": (pts, notes), "inj_home": (pts, notes), "inj_away": (pts, notes)};
    total = projected total points from scoring.project_total (or None)."""
    cfg = C.SPORTS[sport]
    adj = adj or {}
    rest_x, rest_notes = adj.get("rest", (0.0, []))
    ih, ih_notes = adj.get("inj_home", (0.0, []))
    ia, ia_notes = adj.get("inj_away", (0.0, []))
    out = {"model": None, "adj": {"rest": round(rest_x, 2), "rest_notes": rest_notes,
                                  "inj_home": round(ih, 1), "inj_home_notes": ih_notes,
                                  "inj_away": round(ia, 1), "inj_away_notes": ia_notes}}
    if total is not None:
        # a missing player costs his team points on both ends; about half of it shows up in the total
        out["model_total"] = round(total - 0.5 * (ih + ia), 1)
    h, a = g["home"]["id"], g["away"]["id"]
    rh, th, sh = _rating(h, R or {})
    ra, ta, sa = _rating(a, R or {})
    out.update(rating_home=rh, rating_away=ra)
    if rh is None or ra is None:
        out["note"] = "No rating for " + (g["home"]["abbr"] if rh is None else g["away"]["abbr"])
        return out
    if sh != sa:
        fb = R.get("fallback", {})
        if h in fb and a in fb:
            rh, ra, th, ta, sh = fb[h], fb[a], None, None, "fallback"
        else:
            out["note"] = "Ratings on different scales"
            return out
    out["rating_home"], out["rating_away"] = rh, ra
    out["rating_src"] = R.get("source") if sh == "primary" else "ESPN fallback"
    if sport == "ncaab" and sh == "primary" and th and ta:
        diff = (rh - ra) * (th + ta) / 200.0
    else:
        diff = rh - ra
    hfa = 0.0
    if not g["neutral"]:
        hfa = R.get("hfa") if sport == "ncaaf" and sh == "primary" and R.get("hfa") else cfg["hfa"]
        hfa += cfg.get("hfa_team", {}).get(g["home"]["abbr"], 0.0)
    margin = diff + hfa + rest_x - ih + ia
    out.update(model="spread", base_margin=round(diff + hfa, 2), margin=margin,
               model_line_home=round(-margin, 1), hfa_used=hfa)
    return out


def _side(line, price, p):
    be = am_to_prob(price)
    return {"price": price, "line": line, "p": p, "be": be, "edge": p - be,
            "ev": p * (am_to_dec(price) - 1) - (1 - p)}


def _pick(sides):
    best = max(sides, key=lambda s: sides[s]["edge"])
    b = sides[best]
    ok = b["edge"] >= C.EDGE_THRESHOLD and C.MIN_ODDS <= b["price"] <= C.MAX_ODDS
    return best, ok


def value(sport, g, pred, w, tw):
    """Market comparison for both markets. Fair = market moved w (spread) / tw (total) toward the model."""
    cfg = C.SPORTS[sport]
    o = g.get("odds") or {}
    res = {"sides": {}, "gold": False, "flag": False, "best": None, "w": w,
           "tsides": {}, "tgold": False, "tflag": False, "tbest": None, "tw": tw}
    sh = o.get("sp_home")
    if pred.get("model") and sh is not None:
        market_margin = -sh
        gap = pred["margin"] - market_margin
        fair_margin = market_margin + w * gap
        res.update(gap=gap, fair_margin=fair_margin, fair_line_home=round(-fair_margin, 1),
                   flag=abs(gap) > cfg["flag"])
        p_home = norm_cdf((fair_margin + sh) / cfg["sigma"])
        res["sides"] = {"home": _side(sh, o.get("sp_home_price") or -110, p_home),
                        "away": _side(-sh, o.get("sp_away_price") or -110, 1 - p_home)}
        res["best"], ok = _pick(res["sides"])
        res["gold"] = ok and not res["flag"]
    t = o.get("tot")
    if pred.get("model_total") is not None and t is not None:
        tgap = pred["model_total"] - t
        fair_t = t + tw * tgap
        res.update(tgap=tgap, fair_total=round(fair_t, 1), tflag=abs(tgap) > cfg["tflag"])
        p_over = 1 - norm_cdf((t - fair_t) / cfg["tsigma"])
        res["tsides"] = {"over": _side(t, o.get("tot_over_price") or -110, p_over),
                         "under": _side(t, o.get("tot_under_price") or -110, 1 - p_over)}
        res["tbest"], ok = _pick(res["tsides"])
        res["tgold"] = ok and not res["tflag"] and C.BET_TOTALS
    return res
