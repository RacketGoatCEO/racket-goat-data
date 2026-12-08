"""
Merge data/own/<tour>/seasons/*.csv (+ pre1968/*.csv and legends/*.csv) into data/own/<tour>/results.csv
and print a check report. Run: python scripts/merge_seasons.py data/own

Checks: column count, tier/round codes, dates, duplicates, rows per big event
(Slam: 1 F, 2 SF, 4 QF; Tour Finals / 1000: 1 F, 2 SF), and name spellings that only differ by accents/case.
"""
from __future__ import annotations

import csv
import glob
import os
import sys
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime

HEADER = ["year", "event", "tier", "date", "round", "winner", "loser", "winner_seed", "loser_seed", "source"]
TIERS = set("GPFOMAB")
ROUNDS = {"QF", "SF", "F", "BR"}
ALIASES: dict[str, str] = {}
EXPECT = {"G": {"F": 1, "SF": 2, "QF": 4}, "F": {"F": 1, "SF": 2}, "M": {"F": 1, "SF": 2}}


def fold(s: str) -> str:
    s = unicodedata.normalize("NFKD", s)
    return "".join(c for c in s if not unicodedata.combining(c)).lower().replace("-", " ").replace(".", "").strip()


def read(path: str) -> tuple[list[dict], list[str]]:
    rows, problems = [], []
    with open(path, encoding="utf-8-sig", newline="") as f:
        r = csv.reader(f)
        head = next(r, None)
        if not head or [h.strip().lower() for h in head[:10]] != HEADER:
            problems.append(f"{path}: unexpected header {head}")
            return rows, problems
        for i, rec in enumerate(r, start=2):
            if not any(x.strip() for x in rec):
                continue
            if len(rec) != 10:
                problems.append(f"{os.path.basename(path)} line {i}: {len(rec)} columns: {rec[:4]}")
                continue
            d = {k: v.strip() for k, v in zip(HEADER, rec)}
            d["tier"], d["round"] = d["tier"].upper(), d["round"].upper()
            d["_file"] = os.path.relpath(path)
            for k in ("winner", "loser"):
                d[k] = ALIASES.get(d[k], d[k])
            rows.append(d)
    return rows, problems


def merge(root: str, tour: str) -> dict:
    folder = os.path.join(root, tour)
    files = sorted(glob.glob(os.path.join(folder, "seasons", "*.csv")) + glob.glob(os.path.join(folder, "pre1968", "*.csv"))
                   + glob.glob(os.path.join(folder, "legends", "*.csv")))
    al = {}
    ap = os.path.join(folder, "aliases.csv")
    if os.path.exists(ap):
        with open(ap, encoding="utf-8-sig", newline="") as f:
            al = {r["alias"].strip(): r["name"].strip() for r in csv.DictReader(f)}
    rows, problems = [], []
    for p in files:
        ALIASES.clear(); ALIASES.update(al)
        r, pr = read(p)
        rows += r
        problems += pr
    good, seen = [], set()
    for d in rows:
        bad = []
        if d["tier"] not in TIERS:
            bad.append(f"tier {d['tier']!r}")
        if d["round"] not in ROUNDS:
            bad.append(f"round {d['round']!r}")
        try:
            dt = datetime.strptime(d["date"][:10], "%Y-%m-%d").date()
        except ValueError:
            bad.append(f"date {d['date']!r}")
            dt = None
        if not d["winner"] and not d["loser"]:
            bad.append("no players")
        if bad:
            problems.append(f"{d['_file']}: {d['event']} {d['round']}: " + ", ".join(bad))
            continue
        if not d["year"].isdigit():
            d["year"] = str(dt.year)
        key = (d["year"], fold(d["event"]), d["tier"], d["round"], fold(d["winner"]), fold(d["loser"]))
        if key in seen:
            continue
        seen.add(key)
        good.append(d)

    # rows per big event; legends files add pre-1968 Slam SF/QF on top of the finals lists, so only check 1968+
    per = defaultdict(Counter)
    for d in good:
        if d["tier"] in EXPECT and int(d["year"]) >= 1968:
            per[(d["year"], d["event"], d["tier"])][d["round"]] += 1
    shape = []
    for (y, ev, t), c in sorted(per.items()):
        want = EXPECT[t]
        if t == "F":  # round-robin Tour Finals: SF may be missing in some years (e.g. 1970s round robin only)
            want = {"F": 1, "SF": 2}
        diff = {k: c.get(k, 0) for k in want if c.get(k, 0) != want[k]}
        if diff:
            shape.append(f"{y} {ev} ({t}): " + ", ".join(f"{k} {v}/{want[k]}" for k, v in diff.items()))

    # same player, different spelling
    names = Counter()
    for d in good:
        for k in ("winner", "loser"):
            if d[k]:
                names[d[k]] += 1
    byfold = defaultdict(list)
    for n in names:
        byfold[fold(n)].append(n)
    spell = [v for v in byfold.values() if len(v) > 1]

    good.sort(key=lambda d: (d["date"], d["tier"], d["event"], ["QF", "SF", "BR", "F"].index(d["round"])))
    out = os.path.join(folder, "results.csv")
    with open(out, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(HEADER)
        for d in good:
            w.writerow([d[k] for k in HEADER])
    return {"tour": tour, "files": len(files), "rows": len(good), "dropped_dupes": len(rows) - len(good) - sum(1 for p in problems if ": " in p and "columns" not in p),
            "problems": problems, "shape": shape, "spellings": spell, "tiers": Counter(d["tier"] for d in good), "out": out}


if __name__ == "__main__":
    root = sys.argv[1] if len(sys.argv) > 1 else "data/own"
    for tour in ("atp", "wta"):
        r = merge(root, tour)
        print(f"== {tour.upper()}: {r['files']} files, {r['rows']} rows -> {r['out']}  tiers {dict(r['tiers'])}")
        print(f"   problems {len(r['problems'])}, big-event shape issues {len(r['shape'])}, spelling variants {len(r['spellings'])}")
        for k in ("problems", "shape", "spellings"):
            for x in r[k][:400]:
                print(f"   [{k}] {x}")
