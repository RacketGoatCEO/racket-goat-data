#!/usr/bin/env python3
"""
Racket GOAT – GOAT Race engine.

Reads match, ranking and player CSVs in the Jeff Sackmann / Tennis Abstract schema
(tennis_atp / tennis_wta) and writes one minified JSON file per tour:

    public/data/atp_goat.json
    public/data/wta_goat.json

Three pillars of GOAT points:
  A  tournament results   (Grand Slams, Tour Finals, Olympics, 1000s, 500s, 250s)
  B  ranking milestones   (year-end top 5, weeks at No. 1, career-high ranking)
  Q  quality bonus        (late-round wins over the world No. 1 / top 5 at the big events)
  C  peak Elo             (optional, --elo: needs the full match history)

Usage:
    python scripts/build_goat_data.py --raw data/raw --out public/data
    python scripts/build_goat_data.py --raw data/raw --out public/data --tours atp

Input files (per tour folder, e.g. data/raw/atp/):
    atp_matches_YYYY.csv      one per year (any number; later files can add new weeks)
    atp_rankings_*.csv        weekly rankings (ranking_date, rank, player, points)
    atp_players.csv           player_id, name_first, name_last, hand, dob, ioc, ...
    (optional) tiers.json     overrides for tournament tiers by name, see TIER_OVERRIDES

Data: Jeff Sackmann / Tennis Abstract, CC BY-NC-SA 4.0. Not to be published on a
commercial site without the licence holder's permission.
"""
from __future__ import annotations

import argparse
import glob
import json
import math
import os
import re
import sys
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd

# ---------------------------------------------------------------------------
# Configuration: points, tiers, Elo
# ---------------------------------------------------------------------------

# Points per result (W = winner, F = finalist, SF, QF). Olympics: W gold, F silver, BR bronze.
POINTS = {
    "G": {"W": 8, "F": 4, "SF": 2, "QF": 1},   # Grand Slams
    "P": {"W": 8, "F": 4, "SF": 2, "QF": 1},   # pro majors before 1968 (US Pro, French Pro, Wembley Pro), men only
    "F": {"W": 6, "F": 3, "SF": 1},            # Year-end Tour Finals
    "O": {"W": 4, "F": 2, "BR": 1},            # Olympics
    "M": {"W": 4, "F": 2, "SF": 1},            # Masters 1000 / WTA 1000 (and historic equivalents)
    "A": {"W": 2, "F": 1},                     # 500 level
    "B": {"W": 1},                             # 250 level
}

# Breakdown bucket for each tier
BUCKET = {"G": "grand_slams", "P": "grand_slams", "F": "tour_finals", "O": "olympics", "M": "masters_1000", "A": "other_titles", "B": "other_titles"}

# Map the source's tourney_level codes to our tiers. Anything not listed is ignored (Davis/BJK Cup, ITF, challengers...).
LEVEL_MAP = {
    "atp": {"G": "G", "F": "F", "O": "O", "M": "M", "A": "B"},  # 'A' = other tour level; 500s found by name below
    # WTA codes over the years: T1..T5 (Tier I–V, 1988–2008), PM / P (Premier Mandatory / Premier, 2009–2020),
    # I (International), and newer files may use M / A / B style codes. Virginia Slims-era top events are
    # mapped by name (see WTA_M_NAMES) because the old codes do not separate them.
    "wta": {"G": "G", "F": "F", "O": "O", "PM": "M", "T1": "M", "M": "M", "W1000": "M",
            "P": "A", "T2": "A", "A": "A", "W500": "A",
            "I": "B", "T3": "B", "T4": "B", "T5": "B", "B": "B", "W250": "B"},
}

# Name patterns (lower case, regex) that lift an event to a higher tier. Checked in order.
ATP_500_NAMES = [r"rotterdam", r"dubai", r"acapulco", r"rio de janeiro", r"barcelona", r"queen'?s", r"halle", r"hamburg",
                 r"washington", r"beijing", r"tokyo", r"vienna", r"basel", r"memphis", r"doha", r"munich", r"dallas"]
ATP_500_SINCE = 2009  # the 500 category started in 2009 (earlier: Championship Series, treated as 'A' via overrides if wanted)

WTA_M_NAMES = [  # Premier 5 / historic top events treated as 1000 level
    r"dubai", r"doha", r"rome|internazionali", r"canad|toronto|montreal", r"cincinnati", r"tokyo|pan pacific",
    r"wuhan", r"beijing|china open", r"indian wells", r"miami|key biscayne|lipton", r"madrid",
]
WTA_F_NAMES = [r"wta (tour )?finals", r"virginia slims championships", r"tour championships", r"chase championships"]
WTA_NO_POINTS = {"D", "W", "C", "15", "25", "50", "60", "75", "80", "100", "125", ""}  # cup ties, ITF, WTA 125

# Optional per-run overrides: {"atp": {"Some Event": "A"}, "wta": {...}} in data/raw/<tour>/tiers.json

# Round order inside a tournament (for Elo chronology). Lower = earlier.
ROUND_ORDER = {"Q1": 0, "Q2": 1, "Q3": 2, "Q4": 3, "R128": 10, "R64": 11, "R32": 12, "R16": 13, "RR": 14,
               "QF": 15, "SF": 16, "BR": 17, "F": 18, "ER": 9}

# Quality bonus: extra points for beating the world No. 1 (or a No. 2-5) in the late rounds of the big events.
# Ranking = the latest official ranking published before the event started. No bonus before rankings existed.
QUALITY = {"G": {1: 2, 5: 1}, "F": {1: 1}, "O": {1: 1}, "M": {1: 1}}   # {best rank: points}; 5 = No. 2-5
QUALITY_ROUNDS = {"G": {"QF", "SF", "F"}, "F": {"SF", "F"}, "O": {"SF", "F", "BR"}, "M": {"SF", "F"}}

USE_ELO = False             # Elo pillar off by default (needs every match since 1968)
ELO_START = 1500.0
ELO_K = {"G": 32, "F": 24, "O": 24, "M": 24, "A": 16, "B": 16}
ELO_K_OTHER = 12            # matches outside our tiers (Davis Cup, challengers, ...) still move Elo a little
ELO_THRESHOLD = {"atp": 2200, "wta": 2200}
ELO_STEP = 25               # 1 point per 25 Elo above the threshold

RANK_POINTS = {1: 8, 2: 4, 3: 2, 4: 1, 5: 1}   # used for both year-end rank and career-high rank
WEEKS_PER_POINT = 10

RANKINGS_START = {"atp": date(1973, 8, 23), "wta": date(1975, 11, 3)}  # official computer rankings

TOP_N_OUTPUT = 250          # players written to JSON (by total points)
ACTIVE_DAYS = 400           # played a match in the last ~13 months of the data -> active

# Approximate length of an event, so results are dated at the end rather than the start
EVENT_DAYS = {"G": 13, "P": 6, "F": 6, "O": 8, "M": 9, "A": 6, "B": 6}


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------

MATCH_COLS = ["tourney_id", "tourney_name", "surface", "tourney_level", "tourney_date", "match_num",
              "winner_id", "winner_name", "loser_id", "loser_name", "round"]


def _read_csvs(pattern: str, **kw) -> pd.DataFrame:
    files = sorted(glob.glob(pattern))
    if not files:
        return pd.DataFrame()
    frames = [pd.read_csv(f, low_memory=False, encoding="utf-8", encoding_errors="replace", **kw) for f in files]
    return pd.concat(frames, ignore_index=True)


def to_date(v) -> date | None:
    """Sackmann dates are YYYYMMDD integers; tolerate floats, strings and blanks."""
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return None
    s = str(v).split(".")[0].strip()
    if not re.fullmatch(r"\d{8}", s):
        return None
    try:
        return datetime.strptime(s, "%Y%m%d").date()
    except ValueError:
        if s.endswith("00"):  # unknown day, e.g. 19870500
            try:
                return datetime.strptime(s[:6] + "01", "%Y%m%d").date()
            except ValueError:
                return None
        return None


def load_matches(raw: str, tour: str) -> pd.DataFrame:
    df = _read_csvs(os.path.join(raw, tour, f"{tour}_matches_[0-9][0-9][0-9][0-9].csv"))
    if df.empty:
        return df
    for c in MATCH_COLS:
        if c not in df.columns:
            df[c] = np.nan
    df = df[MATCH_COLS].copy()
    df["date"] = df["tourney_date"].map(to_date)
    df = df[df["date"].notna()]
    df["round"] = df["round"].fillna("").astype(str).str.upper()
    df["tourney_level"] = df["tourney_level"].fillna("").astype(str)
    df["tourney_name"] = df["tourney_name"].fillna("").astype(str)
    # Ongoing weekly ingestion appends new files: drop exact repeats of already-processed matches.
    df["match_num"] = pd.to_numeric(df["match_num"], errors="coerce").fillna(-1).astype(int)
    df = df.drop_duplicates(subset=["tourney_id", "match_num", "winner_id", "loser_id", "round"])
    df = df[(df["winner_id"].notna()) & (df["loser_id"].notna())]
    df["winner_id"] = df["winner_id"].astype(int)
    df["loser_id"] = df["loser_id"].astype(int)
    df["ro"] = df["round"].map(ROUND_ORDER).fillna(12).astype(int)
    df = df.sort_values(["date", "tourney_id", "ro", "match_num"], kind="mergesort").reset_index(drop=True)
    return df


def load_rankings(raw: str, tour: str) -> pd.DataFrame:
    df = _read_csvs(os.path.join(raw, tour, f"{tour}_rankings_*.csv"))
    if df.empty:
        return pd.DataFrame(columns=["date", "rank", "player"])
    df = df.rename(columns={"ranking_date": "rd"})
    df["date"] = df["rd"].map(to_date)
    df["rank"] = pd.to_numeric(df["rank"], errors="coerce")
    df["player"] = pd.to_numeric(df["player"], errors="coerce")
    df = df.dropna(subset=["date", "rank", "player"])
    df["rank"] = df["rank"].astype(int)
    df["player"] = df["player"].astype(int)
    start = RANKINGS_START[tour]
    df = df[df["date"] >= start]  # nothing before the first official ranking
    return df[["date", "rank", "player"]].drop_duplicates().sort_values(["date", "rank"]).reset_index(drop=True)


def load_players(raw: str, tour: str) -> dict[int, dict]:
    path = os.path.join(raw, tour, f"{tour}_players.csv")
    out: dict[int, dict] = {}
    if not os.path.exists(path):
        return out
    df = pd.read_csv(path, low_memory=False, encoding="utf-8", encoding_errors="replace")
    for r in df.itertuples(index=False):
        pid = getattr(r, "player_id", None)
        if pid is None or (isinstance(pid, float) and math.isnan(pid)):
            continue
        first = "" if pd.isna(getattr(r, "name_first", "")) else str(r.name_first).strip()
        last = "" if pd.isna(getattr(r, "name_last", "")) else str(r.name_last).strip()
        out[int(pid)] = {"name": (first + " " + last).strip(), "dob": to_date(getattr(r, "dob", None)),
                         "ioc": "" if pd.isna(getattr(r, "ioc", "")) else str(r.ioc)}
    return out


def load_overrides(raw: str, tour: str) -> dict[str, str]:
    path = os.path.join(raw, tour, "tiers.json")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return {k.lower(): v for k, v in json.load(f).items()}
    return {}


# ---------------------------------------------------------------------------
# Tiers
# ---------------------------------------------------------------------------

def tier_of(tour: str, level: str, name: str, year: int, overrides: dict[str, str] | None = None) -> str | None:
    """Our tier (G/F/O/M/A/B) for an event, or None when it earns no tournament points."""
    n = name.lower().strip()
    if overrides and n in overrides:
        return overrides[n] or None
    t = LEVEL_MAP[tour].get(level)
    if tour == "atp":
        if t == "B" and year >= ATP_500_SINCE and any(re.search(p, n) for p in ATP_500_NAMES):
            return "A"
        return t
    # WTA: year-end championships go by name too (their level code varies across the decades)
    if level == "F" or (level not in WTA_NO_POINTS and any(re.search(p, n) for p in WTA_F_NAMES)):
        return "F"
    # Historic top events (Virginia Slims era, Tier I, Premier 5) are lifted to 1000 level by name
    if t in ("A", "B", None) and level not in WTA_NO_POINTS and any(re.search(p, n) for p in WTA_M_NAMES):
        return "M"
    return t


# ---------------------------------------------------------------------------
# Engine
# ---------------------------------------------------------------------------

class Player:
    __slots__ = ("pid", "events", "elo", "peak_elo", "last_match")

    def __init__(self, pid: int):
        self.pid = pid
        self.events: list[tuple[date, str, int]] = []   # (date, bucket, points) for every point gained
        self.elo = ELO_START
        self.peak_elo = ELO_START
        self.last_match: date | None = None


def slug(s: str) -> str:
    import unicodedata
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def best_results(df: pd.DataFrame) -> dict[tuple, dict[int, str]]:
    """Per tournament: player -> best result code (W, F, SF, QF, BR)."""
    res: dict[tuple, dict[int, str]] = {}
    for r in df.itertuples(index=False):
        key = (r.tourney_id, r.date, r.tier)
        d = res.setdefault(key, {})
        rnd = r.round
        if rnd == "F":
            d[r.winner_id] = "W"
            d[r.loser_id] = "F"
        elif rnd == "BR":  # bronze medal match
            d[r.winner_id] = "BR"
        elif rnd == "SF":
            d.setdefault(r.loser_id, "SF")
        elif rnd == "QF":
            d.setdefault(r.loser_id, "QF")
    return res


def compute(tour: str, raw: str, use_elo: bool = USE_ELO) -> dict:
    matches = load_matches(raw, tour)
    rankings = load_rankings(raw, tour)
    players_info = load_players(raw, tour)
    overrides = load_overrides(raw, tour)
    if matches.empty:
        raise SystemExit(f"No {tour} match files found in {os.path.join(raw, tour)}")

    matches["tier"] = [tier_of(tour, lv, nm, d.year, overrides) for lv, nm, d in zip(matches["tourney_level"], matches["tourney_name"], matches["date"])]
    P: dict[int, Player] = {}

    def pl(pid: int) -> Player:
        p = P.get(pid)
        if p is None:
            p = P[pid] = Player(pid)
        return p

    # --- Pillar C: Elo, strict chronological order ---------------------------------------
    for r in matches.itertuples(index=False):
        w, l = pl(r.winner_id), pl(r.loser_id)
        k = ELO_K.get(r.tier, ELO_K_OTHER) if isinstance(r.tier, str) else ELO_K_OTHER
        exp_w = 1.0 / (1.0 + 10 ** ((l.elo - w.elo) / 400.0))
        delta = k * (1.0 - exp_w)
        w.elo += delta
        l.elo -= delta
        if use_elo and w.elo > w.peak_elo:
            # Elo GOAT points are awarded as the peak passes each step above the threshold
            before = elo_points(tour, w.peak_elo)
            w.peak_elo = w.elo
            gained = elo_points(tour, w.peak_elo) - before
            if gained > 0:
                w.events.append((r.date, "peak_elo_pts", gained))
        w.last_match = l.last_match = r.date  # matches are sorted, so this is always the latest

    # --- Pillar A: tournament results -------------------------------------------------------
    scored = matches[matches["tier"].notna()]
    slams = {}
    titles_1000 = {}
    for (tid, d, tier), res in best_results(scored).items():
        when = d + timedelta(days=EVENT_DAYS.get(tier, 6))
        table = POINTS[tier]
        for pid, code in res.items():
            pts = table.get(code, 0)
            if pts:
                pl(pid).events.append((when, BUCKET[tier], pts))
            if code == "W" and tier == "G":
                slams[pid] = slams.get(pid, 0) + 1
            if code == "W" and tier == "M":
                titles_1000[pid] = titles_1000.get(pid, 0) + 1

    # --- Quality bonus: big-match wins over the No. 1 / top 5 ---------------------------------
    wins_no1: dict[int, int] = {}
    wins_top5: dict[int, int] = {}
    if not rankings.empty:
        import bisect
        top5r = rankings[rankings["rank"] <= 5]
        rdates = sorted(top5r["date"].unique())
        top_at = {d: dict(zip(g["player"], g["rank"])) for d, g in top5r.groupby("date")}
        q = scored[scored["tier"].isin(list(QUALITY))]
        for r in q.itertuples(index=False):
            if r.round not in QUALITY_ROUNDS[r.tier]:
                continue
            i = bisect.bisect_right(rdates, r.date) - 1
            if i < 0:
                continue  # before the first official ranking
            rk = top_at[rdates[i]].get(r.loser_id)
            if rk is None:
                continue
            table = QUALITY[r.tier]
            pts = table.get(1, 0) if rk == 1 else table.get(5, 0)
            wins_top5[r.winner_id] = wins_top5.get(r.winner_id, 0) + 1
            if rk == 1:
                wins_no1[r.winner_id] = wins_no1.get(r.winner_id, 0) + 1
            if pts:
                pl(r.winner_id).events.append((r.date + timedelta(days=EVENT_DAYS.get(r.tier, 6)), "quality_wins", pts))

    # --- Pillar B: ranking milestones -------------------------------------------------------
    weeks_no1: dict[int, int] = {}
    ye_no1: dict[int, int] = {}
    if not rankings.empty:
        dates = sorted(rankings["date"].unique())
        no1 = rankings[rankings["rank"] == 1].drop_duplicates("date").set_index("date")["player"].to_dict()
        # weeks at No. 1: each ranking date counts for the days until the next one (rankings can be frozen for weeks)
        acc_days: dict[int, int] = {}
        for i, d in enumerate(dates):
            pid = no1.get(d)
            if pid is None:
                continue
            nxt = dates[i + 1] if i + 1 < len(dates) else d + timedelta(days=7)
            before = acc_days.get(pid, 0) // 7 // WEEKS_PER_POINT
            acc_days[pid] = acc_days.get(pid, 0) + min((nxt - d).days, 7 * 8)  # cap long freezes at 8 weeks
            after = acc_days[pid] // 7 // WEEKS_PER_POINT
            if after > before:
                pl(int(pid)).events.append((nxt, "rankings", after - before))
        weeks_no1 = {p: v // 7 for p, v in acc_days.items()}
        # year-end ranking: last ranking date of each finished year
        last_year = max(dates).year
        by_year = {}
        for d in dates:
            by_year[d.year] = d
        for y, d in by_year.items():
            if y == last_year and d.month < 12:
                continue  # year not finished yet
            top = rankings[(rankings["date"] == d) & (rankings["rank"] <= 5)]
            for rk, pid in zip(top["rank"], top["player"]):
                pl(int(pid)).events.append((date(y, 12, 31), "rankings", RANK_POINTS[int(rk)]))
                if rk == 1:
                    ye_no1[int(pid)] = ye_no1.get(int(pid), 0) + 1
        # career-high ranking: points the first time a player reaches No. 5, 4 ... 1 (only the best counts)
        top5 = rankings[rankings["rank"] <= 5].sort_values(["date", "rank"])
        best: dict[int, int] = {}
        for d, rk, pid in zip(top5["date"], top5["rank"], top5["player"]):
            pid = int(pid)
            old = best.get(pid)
            if old is None or rk < old:
                gained = RANK_POINTS[int(rk)] - (RANK_POINTS[old] if old else 0)
                best[pid] = int(rk)
                if gained > 0:
                    pl(pid).events.append((d, "rankings", gained))

    # --- Output ----------------------------------------------------------------------------
    data_end = max(matches["date"].max(), rankings["date"].max() if not rankings.empty else date.min)
    out_players = []
    for pid, p in P.items():
        if not p.events:
            continue
        p.events.sort(key=lambda e: e[0])
        bd = {"grand_slams": 0, "tour_finals": 0, "olympics": 0, "masters_1000": 0, "other_titles": 0, "rankings": 0, "quality_wins": 0}
        if use_elo:
            bd["peak_elo_pts"] = 0
        for _, b, v in p.events:
            bd[b] += v
        total = sum(bd.values())
        info = players_info.get(pid, {})
        name = info.get("name") or str(pid)
        dob = info.get("dob")
        out_players.append({
            "id": slug(name) or str(pid),
            "name": name,
            "country": info.get("ioc", ""),
            "birth_date": dob.isoformat() if dob else None,
            "active": bool(p.last_match and (data_end - p.last_match).days <= ACTIVE_DAYS),
            "total_points": total,
            "breakdown": bd,
            "stats": {
                "slams_won": slams.get(pid, 0),
                "titles_1000": titles_1000.get(pid, 0),
                "weeks_no_1": weeks_no1.get(pid, 0),
                "year_end_no_1": ye_no1.get(pid, 0),
                "wins_vs_no_1": wins_no1.get(pid, 0),
                "wins_vs_top_5": wins_top5.get(pid, 0),
                **({"peak_elo": int(round(p.peak_elo))} if use_elo else {}),
            },
            "race_timeline": timeline(p.events, dob),
        })
    out_players.sort(key=lambda x: (-x["total_points"], x["name"]))
    # unique ids
    seen: dict[str, int] = {}
    for x in out_players:
        if x["id"] in seen:
            seen[x["id"]] += 1
            x["id"] = f"{x['id']}-{seen[x['id']]}"
        else:
            seen[x["id"]] = 1
    return {
        "last_updated": date.today().isoformat(),
        "data_until": data_end.isoformat(),
        "tour": tour.upper(),
        "source": "Jeff Sackmann / Tennis Abstract (CC BY-NC-SA 4.0)",
        "players": out_players[:TOP_N_OUTPUT],
    }


def elo_points(tour: str, peak: float) -> int:
    return max(0, int(math.floor((peak - ELO_THRESHOLD[tour]) / ELO_STEP)))


def timeline(events: list[tuple[date, str, int]], dob: date | None) -> list[dict]:
    """Cumulative points, one point per month in which the total changed (keeps the JSON small)."""
    out: list[dict] = []
    total = 0
    for d, _, v in events:
        total += v
        key = d.replace(day=1).isoformat()
        age = round((d - dob).days / 365.25, 2) if dob else None
        row = {"date": d.isoformat(), "age": age, "cumulative_pts": total}
        if out and out[-1]["date"][:7] == key[:7]:
            out[-1] = row
        else:
            out.append(row)
    return out


def write(data: dict, out_dir: str, tour: str) -> str:
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, f"{tour}_goat.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    return path


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Build Racket GOAT race JSON files.")
    ap.add_argument("--format", choices=["own", "sackmann"], default="own", help="own = our compiled public facts (default)")
    ap.add_argument("--raw", default=None, help="folder with atp/ and wta/ subfolders (default data/own or data/raw)")
    ap.add_argument("--out", default="public/data", help="output folder for *_goat.json")
    ap.add_argument("--tours", default="atp,wta")
    ap.add_argument("--elo", action="store_true", help="add the peak-Elo pillar (needs the full match history)")
    a = ap.parse_args(argv)
    for tour in [t.strip().lower() for t in a.tours.split(",") if t.strip()]:
        if a.format == "own":
            import own_data
            gap = own_data.missing_players(tour, a.raw or "data/own")
            if gap:
                print(f"{tour.upper()}: {len(gap)} names missing in players.csv, e.g. {gap[:5]}")
            data = own_data.compute_own(tour, a.raw or "data/own")
        else:
            data = compute(tour, a.raw or "data/raw", use_elo=a.elo)
        path = write(data, a.out, tour)
        top = ", ".join(f"{p['name']} {p['total_points']}" for p in data["players"][:5])
        print(f"{tour.upper()}: {len(data['players'])} players -> {path}\n  top 5: {top}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
