"""
Racket GOAT's own GOAT dataset: public facts compiled by us (no third-party database).

Folder layout (one per tour):  data/own/atp/ , data/own/wta/

players.csv      name,country,birth_date                      (birth_date YYYY-MM-DD, may be blank)
results.csv      year,event,tier,date,round,winner,loser,winner_seed,loser_seed,source
                   tier:  G Slam · P pro major before 1968 (men; same points as a Slam, counted as pro_majors_won) · F Tour Finals · O Olympics · M 1000 level · A 500 level · B 250 level
                   date:  first day of the event (YYYY-MM-DD)
                   round: QF, SF, F (and BR = Olympic bronze match). What to record per tier:
                          G  QF, SF, F         F/O/M  SF, F (O also BR)       A  F        B  F (loser may be blank)
                   seeds: optional, used for the quality bonus against No. 2-5
no1.csv          player,start,end                              (each spell at world No. 1; end blank = still No. 1)
year_end.csv     year,rank,player                              (year-end ranks 1-5; before computer rankings only
                                                                 rank 1 = the historic world No. 1 from experts' lists)
career_high.csv  player,rank,date                              (each step a player reached in the top 5: e.g. 3 then 1)
current_top.csv  rank,player,country,birth_date                (current ATP/WTA top 150 = the "active" players; updated weekly)
active_extra.csv player                                        (optional: also active, e.g. injured players outside the top 150)
sources.md       where the facts were checked (free text)

The output JSON has the same schema as build_goat_data.py, so the website does not care which builder ran.
"""
from __future__ import annotations

import csv
import os
from datetime import date, datetime, timedelta

import build_goat_data as g

QUALITY_SEEDS = range(2, 6)  # a seeded No. 2-5 counts as a top-5 opponent


def _d(s: str | None) -> date | None:
    s = (s or "").strip()
    if not s:
        return None
    try:
        return datetime.strptime(s[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


NAME_COLS = ("winner", "loser", "player", "name")


def _aliases(folder: str) -> dict[str, str]:
    """aliases.csv (alias,name): other spellings / maiden or married names -> the one name we use."""
    path = os.path.join(folder, "aliases.csv")
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8-sig", newline="") as f:
        return {r["alias"].strip(): r["name"].strip() for r in csv.DictReader(f) if r.get("alias") and r.get("name")}


def _rows(folder: str, name: str) -> list[dict]:
    path = os.path.join(folder, name)
    if not os.path.exists(path):
        return []
    al = _aliases(folder) if name != "aliases.csv" else {}
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = [{k.strip(): (v or "").strip() for k, v in r.items() if k} for r in csv.DictReader(f)]
    for r in rows:
        for k in NAME_COLS:
            if r.get(k) in al:
                r[k] = al[r[k]]
    return rows


def compute_own(tour: str, root: str, today: date | None = None) -> dict:
    folder = os.path.join(root, tour)
    players = {r["name"]: r for r in _rows(folder, "players.csv")}
    results = _rows(folder, "results.csv")
    no1 = _rows(folder, "no1.csv")
    year_end = _rows(folder, "year_end.csv")
    highs = _rows(folder, "career_high.csv")
    current = {r["player"]: r for r in _rows(folder, "current_top.csv") if r.get("player")}
    for r in _rows(folder, "active_extra.csv"):  # manual: injured players etc. who still count as active (column: player)
        if r.get("player"):
            current.setdefault(r["player"], {"player": r["player"], "rank": ""})
    for p, r in current.items():  # current ranking also fills missing country / birth date
        info = players.setdefault(p, {"name": p})
        for k in ("country", "birth_date"):
            if not info.get(k) and r.get(k):
                info[k] = r[k]
    if not results:
        raise SystemExit(f"No results.csv for {tour} in {folder}")
    today = today or date.today()
    rank_start = g.RANKINGS_START[tour]

    events: dict[str, list] = {}
    stats: dict[str, dict] = {}
    last_seen: dict[str, date] = {}

    def add(name: str, when: date, bucket: str, pts: int) -> None:
        if name and pts:
            events.setdefault(name, []).append((when, bucket, pts))

    def st(name: str) -> dict:
        return stats.setdefault(name, {"slams_won": 0, "titles_1000": 0, "weeks_no_1": 0, "year_end_no_1": 0, "wins_vs_no_1": 0, "wins_vs_top_5": 0, "pro_majors_won": 0})

    # world No. 1 on a given day
    spells = []
    for r in no1:
        s, e = _d(r.get("start")), _d(r.get("end")) or today
        if s:
            spells.append((s, e, r["player"]))

    def no1_on(d: date) -> str | None:
        for s, e, p in spells:
            if s <= d <= e:
                return p
        return None

    # --- Tournament results + quality bonus ---------------------------------------------------
    best: dict[tuple, dict[str, str]] = {}
    for r in results:
        d, tier, rnd = _d(r.get("date")), r.get("tier", "").upper(), r.get("round", "").upper()
        if not d or tier not in g.POINTS:
            continue
        key = (r.get("year") or str(d.year), r.get("event", ""), tier, d)
        res = best.setdefault(key, {})
        w, l = r.get("winner", ""), r.get("loser", "")
        for p in (w, l):
            if p:
                last_seen[p] = max(last_seen.get(p, d), d)
        if rnd == "F":
            res[w] = "W"
            if l:
                res[l] = "F"
        elif rnd == "BR":
            res[w] = "BR"
        elif rnd == "SF" and l:
            res.setdefault(l, "SF")
        elif rnd == "QF" and l:
            res.setdefault(l, "QF")
        # quality bonus (only once official rankings exist)
        if tier in g.QUALITY and rnd in g.QUALITY_ROUNDS[tier] and l and d >= rank_start:
            seed = int(r["loser_seed"]) if (r.get("loser_seed") or "").isdigit() else None
            is_no1 = no1_on(d) == l
            if is_no1 or (seed in QUALITY_SEEDS):
                table = g.QUALITY[tier]
                pts = table.get(1, 0) if is_no1 else table.get(5, 0)
                st(w)["wins_vs_top_5"] += 1
                if is_no1:
                    st(w)["wins_vs_no_1"] += 1
                add(w, d + timedelta(days=g.EVENT_DAYS[tier]), "quality_wins", pts)
    for (_, _, tier, d), res in best.items():
        when = d + timedelta(days=g.EVENT_DAYS[tier])
        for p, code in res.items():
            add(p, when, g.BUCKET[tier], g.POINTS[tier].get(code, 0))
            if code == "W" and tier == "G":
                st(p)["slams_won"] += 1
            if code == "W" and tier == "P":
                st(p)["pro_majors_won"] += 1
            if code == "W" and tier == "M":
                st(p)["titles_1000"] += 1

    # --- Rankings: weeks at No. 1 (1 point per 10 weeks), year-end top 5, career high ----------
    days_at: dict[str, int] = {}
    for s, e, p in sorted(spells):
        d = s
        while d <= e:  # walk week by week so the points land on the right date in the race
            before = days_at.get(p, 0) // 7 // g.WEEKS_PER_POINT
            step = min(7, (e - d).days + 1)
            days_at[p] = days_at.get(p, 0) + step
            after = days_at[p] // 7 // g.WEEKS_PER_POINT
            if after > before:
                add(p, d + timedelta(days=step - 1), "rankings", after - before)
            d += timedelta(days=7)
        last_seen[p] = max(last_seen.get(p, e), e)
    for p, v in days_at.items():
        st(p)["weeks_no_1"] = v // 7
    for r in year_end:
        rk, y = int(r["rank"]), int(r["year"])
        if 1 <= rk <= 5:
            add(r["player"], date(y, 12, 31), "rankings", g.RANK_POINTS[rk])
            if rk == 1:
                st(r["player"])["year_end_no_1"] += 1
    hb: dict[str, int] = {}
    for r in sorted(highs, key=lambda r: (r.get("date", ""), -int(r["rank"]))):
        p, rk, d = r["player"], int(r["rank"]), _d(r.get("date"))
        if not d or not 1 <= rk <= 5:
            continue
        old = hb.get(p)
        if old is None or rk < old:
            add(p, d, "rankings", g.RANK_POINTS[rk] - (g.RANK_POINTS[old] if old else 0))
            hb[p] = rk

    # --- Output (same schema as build_goat_data.py) ------------------------------------------
    data_end = max(list(last_seen.values()) + [date(1968, 1, 1)])
    for p in current:  # current top 150 without any points still appear (0 points) for the active toggle
        events.setdefault(p, [])
    out = []
    for name, ev in events.items():
        ev.sort(key=lambda e: e[0])
        bd = {"grand_slams": 0, "tour_finals": 0, "olympics": 0, "masters_1000": 0, "other_titles": 0, "rankings": 0, "quality_wins": 0}
        for _, b, v in ev:
            bd[b] += v
        info = players.get(name, {})
        dob = _d(info.get("birth_date"))
        out.append({
            "id": g.slug(name),
            "name": name,
            "country": info.get("country", ""),
            "birth_date": dob.isoformat() if dob else None,
            # active = in the current top 150 (current_top.csv); without that file, fall back to recent results
            "active": (name in current) if current else bool(last_seen.get(name) and (today - last_seen[name]).days <= g.ACTIVE_DAYS),
            "current_rank": int(current[name]["rank"]) if name in current and current[name].get("rank", "").isdigit() else None,
            "total_points": sum(bd.values()),
            "breakdown": bd,
            "stats": st(name),
            "race_timeline": g.timeline(ev, dob),
        })
    out.sort(key=lambda x: (-x["total_points"], x["name"]))
    return {"last_updated": today.isoformat(), "data_until": data_end.isoformat(), "tour": tour.upper(),
            "source": "Racket GOAT, compiled from public records", "players": out}  # every player with points (all title winners)


def missing_players(tour: str, root: str) -> list[str]:
    """Names used in the fact files but missing from players.csv (to keep the data tidy)."""
    folder = os.path.join(root, tour)
    known = {r["name"] for r in _rows(folder, "players.csv")}
    used = set()
    for r in _rows(folder, "results.csv"):
        used.update(x for x in (r.get("winner"), r.get("loser")) if x)
    for f, k in (("no1.csv", "player"), ("year_end.csv", "player"), ("career_high.csv", "player"), ("current_top.csv", "player")):
        used.update(r[k] for r in _rows(folder, f) if r.get(k))
    return sorted(used - known)
