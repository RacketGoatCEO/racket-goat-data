#!/usr/bin/env python3
"""
Writes a small, made-up tennis history in the Sackmann CSV schema, for building and testing
the GOAT Race before real data is allowed. All players are fictional.

    python scripts/make_sample_data.py --out data/sample
    python scripts/build_goat_data.py --raw data/sample --out public/data-sample

Each tour gets 360 fictional players born 1945–2008. Every season has 4 Slams (64 draw),
Tour Finals (8 players, round robin + SF + F), 7 x 1000 (32 draw), 4 x 500 and 8 x 250 (16 draw),
and the Olympics every 4 years from 1988. Rankings are published weekly from the official start
dates (ATP Aug 1973, WTA Nov 1975), so the pre-ranking years are covered too.
"""
from __future__ import annotations

import argparse
import csv
import math
import os
import random
from datetime import date, timedelta

FIRST = ["Aron", "Bela", "Cato", "Dario", "Elio", "Fenn", "Goran", "Hale", "Ivo", "Jory", "Kai", "Lior", "Matti", "Nils",
         "Oren", "Pavo", "Quin", "Rasmus", "Sten", "Tavi", "Ulf", "Vidar", "Wim", "Xavi", "Yann", "Zeno"]
FIRST_W = ["Alva", "Bria", "Cleo", "Dina", "Ebba", "Freja", "Greta", "Hedda", "Ines", "Juna", "Kaia", "Liv", "Maja",
           "Nora", "Olga", "Petra", "Rina", "Saga", "Tilda", "Una", "Vera", "Wilma", "Ylva", "Zara"]
LAST = ["Arvola", "Brenner", "Castell", "Dravik", "Ekholm", "Falk", "Granlund", "Holtz", "Isaksen", "Jarvik", "Kessler",
        "Lindqvist", "Morel", "Norberg", "Ostrand", "Pellas", "Quist", "Rovan", "Sandell", "Tarvo", "Ulvang", "Vester",
        "Wahl", "Ystad", "Zander", "Aalto", "Berglund", "Corvin", "Dahlby", "Engstrom"]
COUNTRIES = ["DEN", "SWE", "NOR", "FIN", "ESP", "FRA", "GER", "ITA", "USA", "AUS", "ARG", "SUI", "SRB", "GBR", "CZE"]

SLAMS = [("Southern Open", 1, 14, "Hard"), ("Clay Open", 5, 26, "Clay"), ("Grass Championships", 6, 26, "Grass"), ("Eastern Open", 8, 26, "Hard")]
M1000 = [("Desert Masters", 3, 6), ("Coast Masters", 3, 20), ("Harbour Masters", 4, 12), ("Capital Masters", 5, 3),
         ("Lakeside Masters", 7, 28), ("River Masters", 8, 9), ("Autumn Masters", 10, 6)]
M500 = [("Rotterdam", 2, 10), ("Halle", 6, 15), ("Washington", 7, 30), ("Vienna", 10, 20)]
M250 = [(f"Open {c}", m, d) for c, m, d in [("Nord", 1, 5), ("Sur", 2, 2), ("Este", 2, 23), ("Oeste", 4, 24), ("Alto", 5, 15),
                                             ("Bajo", 6, 5), ("Mar", 7, 14), ("Sol", 9, 20)]]
ROUNDS = {64: ["R64", "R32", "R16", "QF", "SF", "F"], 32: ["R32", "R16", "QF", "SF", "F"], 16: ["R16", "QF", "SF", "F"],
          8: ["QF", "SF", "F"]}


class P:
    def __init__(self, pid, name, dob, ioc, talent, peak_age):
        self.pid, self.name, self.dob, self.ioc, self.talent, self.peak_age = pid, name, dob, ioc, talent, peak_age

    def skill(self, d: date) -> float:
        age = (d - self.dob).days / 365.25
        if age < 16 or age > 39:
            return -99
        return self.talent - 0.012 * (age - self.peak_age) ** 2 * 10


def make_players(tour: str, rnd: random.Random) -> list[P]:
    firsts = FIRST if tour == "atp" else FIRST_W
    out, used = [], set()
    base = 100000 if tour == "atp" else 200000
    for i in range(360):
        while True:
            nm = f"{rnd.choice(firsts)} {rnd.choice(LAST)}"
            if nm not in used:
                used.add(nm)
                break
        year = 1945 + int(i * 63 / 360)
        dob = date(year, rnd.randint(1, 12), rnd.randint(1, 28))
        talent = rnd.gauss(10, 1.4)
        out.append(P(base + i, nm, dob, rnd.choice(COUNTRIES), talent, rnd.uniform(24, 29)))
    # a few generational greats, as in real history
    for k, idx in enumerate([30, 120, 220, 270, 290, 310]):
        out[idx].talent = 14.5 - k * 0.15
    return out


def play(a: P, b: P, d: date, rnd: random.Random) -> tuple[P, P]:
    diff = a.skill(d) - b.skill(d)
    pa = 1 / (1 + math.exp(-diff * 0.9))
    return (a, b) if rnd.random() < pa else (b, a)


def entrants(pl: list[P], d: date, n: int, rnd: random.Random, strength: float) -> list[P]:
    alive = [p for p in pl if p.skill(d) > -50]
    alive.sort(key=lambda p: -(p.skill(d) + rnd.gauss(0, strength)))
    return alive[:n]


def knockout(field: list[P], d: date, rnd: random.Random, rows: list, tid: str, name: str, level: str, surface: str, start_num=1):
    rounds = ROUNDS[len(field)]
    # seeding: best skill spread through the draw
    field = sorted(field, key=lambda p: -p.skill(d))
    order = seed_order(len(field))
    cur = [field[i] for i in order]
    num = start_num
    results = {}
    for rd in rounds:
        nxt = []
        for i in range(0, len(cur), 2):
            w, l = play(cur[i], cur[i + 1], d, rnd)
            rows.append([tid, name, surface, len(field), level, d.strftime("%Y%m%d"), num, w.pid, w.name, l.pid, l.name, rd])
            num += 1
            nxt.append(w)
            results[l.pid] = rd
        cur = nxt
    results[cur[0].pid] = "W"
    return results, num


def seed_order(n: int) -> list[int]:
    o = [0, 1]
    while len(o) < n:
        m = len(o) * 2
        o = [x for s in o for x in (s, m - 1 - s)]
    return o


def build(tour: str, out: str, seed: int = 7) -> None:
    rnd = random.Random(seed + (0 if tour == "atp" else 1))
    pl = make_players(tour, rnd)
    rows: list = []
    events: list = []  # for ranking points: (date, pid, pts)
    rp = {"G": {"W": 2000, "F": 1200, "SF": 720, "QF": 360, "R16": 180, "R32": 90, "R64": 45},
          "M": {"W": 1000, "F": 600, "SF": 360, "QF": 180, "R16": 90, "R32": 45},
          "A": {"W": 500, "F": 300, "SF": 180, "QF": 90, "R16": 45},
          "F": {"W": 1300, "F": 800, "SF": 400, "RR": 200}, "O": {}}
    lv = {"atp": {"G": "G", "M": "M", "A": "A", "B": "A", "F": "F", "O": "O"},
          "wta": {"G": "G", "M": "PM", "A": "P", "B": "I", "F": "F", "O": "O"}}[tour]
    for year in range(1968, 2027):
        cal = []
        for nm, m, dd, sf in SLAMS:
            cal.append(("G", nm, date(year, m, dd), sf, 64))
        if year >= 1970:
            for nm, m, dd in M1000:
                cal.append(("M", nm if tour == "atp" else nm.replace("Masters", "Open"), date(year, m, dd), "Hard", 32))
        for nm, m, dd in M500:
            cal.append(("A" if year >= 2009 or tour == "wta" else "B", nm, date(year, m, dd), "Hard", 16))
        for nm, m, dd in M250:
            cal.append(("B", nm, date(year, m, dd), "Clay", 16))
        if year >= 1988 and year % 4 == 0:
            cal.append(("O", "Olympics", date(year, 7, 27), "Hard", 32))
        cal.sort(key=lambda e: e[2])
        for k, (tier, nm, d, sf, draw) in enumerate(cal):
            if year == 2026 and d > date(2026, 11, 30):
                continue
            tid = f"{year}-{tour}-{k:03d}"
            field = entrants(pl, d, draw, rnd, 1.2 if tier in ("G", "O") else 2.5)
            if len(field) < draw:
                continue
            res, num = knockout(field, d, rnd, rows, tid, nm, lv[tier], sf)
            if tier == "O":  # bronze match between the semi-final losers
                sfl = [pid for pid, r in res.items() if r == "SF"]
                a, b = [p for p in pl if p.pid in sfl]
                w, l = play(a, b, d, rnd)
                rows.append([tid, nm, sf, draw, "O", d.strftime("%Y%m%d"), num, w.pid, w.name, l.pid, l.name, "BR"])
            for pid, r in res.items():
                pts = rp.get(tier if tier in rp else "A", {}).get(r, 20) if tier != "B" else {"W": 250, "F": 150, "SF": 90}.get(r, 20)
                events.append((d + timedelta(days=13 if tier == "G" else 6), pid, pts))
        # Tour Finals: top 8 by the year's points, round robin in two groups, then SF and F
        d = date(year, 11, 10)
        if year == 2026 and d > date(2026, 11, 30):
            continue
        yp = {}
        for ed, pid, pts in events:
            if ed.year == year:
                yp[pid] = yp.get(pid, 0) + pts
        top8 = [p for p in sorted(pl, key=lambda p: -yp.get(p.pid, 0))][:8]
        if len(top8) == 8:
            tid = f"{year}-{tour}-fin"
            nm = "Tour Finals" if tour == "atp" else "WTA Finals"
            num = 1
            groups = [top8[0::2], top8[1::2]]
            semis = []
            for g in groups:
                wins = {p.pid: 0 for p in g}
                for i in range(4):
                    for j in range(i + 1, 4):
                        w, l = play(g[i], g[j], d, rnd)
                        rows.append([tid, nm, "Hard", 8, "F", d.strftime("%Y%m%d"), num, w.pid, w.name, l.pid, l.name, "RR"])
                        num += 1
                        wins[w.pid] += 1
                semis += sorted(g, key=lambda p: -wins[p.pid])[:2]
            s1 = play(semis[0], semis[3], d, rnd)
            s2 = play(semis[2], semis[1], d, rnd)
            for (w, l) in (s1, s2):
                rows.append([tid, nm, "Hard", 8, "F", d.strftime("%Y%m%d"), num, w.pid, w.name, l.pid, l.name, "SF"])
                num += 1
            w, l = play(s1[0], s2[0], d, rnd)
            rows.append([tid, nm, "Hard", 8, "F", d.strftime("%Y%m%d"), num, w.pid, w.name, l.pid, l.name, "F"])
            for pid, pts in [(w.pid, 1300), (l.pid, 800), (s1[1].pid, 400), (s2[1].pid, 400)]:
                events.append((d + timedelta(days=6), pid, pts))

    folder = os.path.join(out, tour)
    os.makedirs(folder, exist_ok=True)
    head = ["tourney_id", "tourney_name", "surface", "draw_size", "tourney_level", "tourney_date", "match_num",
            "winner_id", "winner_name", "loser_id", "loser_name", "round"]
    by_year: dict[str, list] = {}
    for r in rows:
        by_year.setdefault(r[5][:4], []).append(r)
    for y, rs in by_year.items():
        with open(os.path.join(folder, f"{tour}_matches_{y}.csv"), "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(head)
            w.writerows(rs)
    with open(os.path.join(folder, f"{tour}_players.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["player_id", "name_first", "name_last", "hand", "dob", "ioc", "height", "wikidata_id"])
        for p in pl:
            fn, ln = p.name.split(" ", 1)
            w.writerow([p.pid, fn, ln, "R", p.dob.strftime("%Y%m%d"), p.ioc, "", ""])
    # weekly rankings from rolling 52-week points
    start = date(1973, 8, 27) if tour == "atp" else date(1975, 11, 3)
    events.sort()
    with open(os.path.join(folder, f"{tour}_rankings_sample.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["ranking_date", "rank", "player", "points"])
        d = start
        i0 = 0
        window: list = []
        while d <= date(2026, 11, 30):
            while i0 < len(events) and events[i0][0] <= d:
                window.append(events[i0])
                i0 += 1
            window = [e for e in window if (d - e[0]).days < 364]
            tot: dict[int, int] = {}
            for _, pid, pts in window:
                tot[pid] = tot.get(pid, 0) + pts
            for rk, (pid, pts) in enumerate(sorted(tot.items(), key=lambda x: -x[1])[:100], 1):
                w.writerow([d.strftime("%Y%m%d"), rk, pid, pts])
            d += timedelta(days=7)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data/sample")
    a = ap.parse_args()
    for t in ("atp", "wta"):
        build(t, a.out)
    print("sample data written to", a.out)
