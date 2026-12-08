"""Tests for the GOAT Race engine. Run: python -m pytest -q tests"""
import csv
import json
import os
import sys

import pytest

HERE = os.path.dirname(__file__)
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import build_goat_data as g  # noqa: E402


# ---------- tiers -----------------------------------------------------------------------

@pytest.mark.parametrize("level,name,year,want", [
    ("G", "Wimbledon", 2008, "G"),
    ("F", "Tour Finals", 2019, "F"),
    ("O", "Olympics", 2012, "O"),
    ("M", "Indian Wells Masters", 2017, "M"),
    ("A", "Rotterdam", 2015, "A"),     # 500 since 2009
    ("A", "Rotterdam", 2005, "B"),     # before the 500 category
    ("A", "Open Nord", 2015, "B"),     # 250
    ("D", "Davis Cup WG F: ESP vs ARG", 2011, None),
])
def test_atp_tiers(level, name, year, want):
    assert g.tier_of("atp", level, name, year) == want


@pytest.mark.parametrize("level,name,year,want", [
    ("T1", "Miami", 1995, "M"),                          # Tier I
    ("PM", "Indian Wells", 2015, "M"),                   # Premier Mandatory
    ("P", "Cincinnati", 2016, "M"),                      # Premier 5 by name
    ("P", "Eastbourne", 2016, "A"),                      # Premier (700/500)
    ("I", "Bastad", 2014, "B"),                          # International
    ("P", "Virginia Slims Championships", 1986, "F"),    # historic year-end event
    ("A", "Virginia Slims of Florida", 1987, "A"),
    ("D", "Fed Cup", 1990, None),
    ("W", "Virginia Slims Championships", 1980, None),   # ITF-level row never scores
])
def test_wta_tiers(level, name, year, want):
    assert g.tier_of("wta", level, name, year) == want


def test_overrides_win():
    assert g.tier_of("atp", "A", "Some Event", 2000, {"some event": "M"}) == "M"


def test_elo_points_curve():
    assert g.elo_points("atp", 2100) == 0
    assert g.elo_points("atp", 2224.9) == 0
    assert g.elo_points("atp", 2225) == 1
    assert g.elo_points("atp", 2400) == 8


# ---------- engine on a hand-made mini tour ---------------------------------------------

HEAD = ["tourney_id", "tourney_name", "surface", "draw_size", "tourney_level", "tourney_date", "match_num",
        "winner_id", "winner_name", "loser_id", "loser_name", "round"]


def write_tour(tmp, tour="atp"):
    d = tmp / tour
    d.mkdir(parents=True)
    names = {1: "Ann A", 2: "Bo B", 3: "Cy C", 4: "Di D", 5: "Ed E", 6: "Fi F", 7: "Gu G", 8: "Hal H"}
    rows = []
    # 1969 Slam (before computer rankings): 8 draw, 1 beats 2 in the final
    def slam(tid, date, level="G", name="Big Open"):
        out, n = [], 1
        for w, l in [(1, 8), (4, 5), (3, 6), (2, 7)]:
            out.append([tid, name, "Hard", 8, level, date, n, w, names[w], l, names[l], "QF"]); n += 1
        for w, l in [(1, 4), (2, 3)]:
            out.append([tid, name, "Hard", 8, level, date, n, w, names[w], l, names[l], "SF"]); n += 1
        out.append([tid, name, "Hard", 8, level, date, n, 1, names[1], 2, names[2], "F"])
        return out
    rows += slam("1969-1", "19690601")
    rows += slam("1974-1", "19740601")
    rows += slam("1974-1", "19740601")       # duplicate ingestion of the same event must not count twice
    rows += slam("1974-2", "19740801", "M", "Masters One")
    with open(d / f"{tour}_matches_1969.csv", "w", newline="") as f:
        w = csv.writer(f); w.writerow(HEAD); w.writerows([r for r in rows if r[5].startswith("1969")])
    with open(d / f"{tour}_matches_1974.csv", "w", newline="") as f:
        w = csv.writer(f); w.writerow(HEAD); w.writerows([r for r in rows if r[5].startswith("1974")])
    with open(d / f"{tour}_players.csv", "w", newline="") as f:
        w = csv.writer(f); w.writerow(["player_id", "name_first", "name_last", "hand", "dob", "ioc"])
        for pid, nm in names.items():
            fn, ln = nm.split()
            w.writerow([pid, fn, ln, "R", "19500100" if pid == 1 else f"1950010{pid}", "DEN"])
    # rankings: 1972 rows (before the official start) must be ignored; 1974 weekly, player 1 No. 1 for 20 weeks
    with open(d / f"{tour}_rankings_70s.csv", "w", newline="") as f:
        w = csv.writer(f); w.writerow(["ranking_date", "rank", "player", "points"])
        w.writerow(["19720103", 1, 8, 100])
        import datetime as dt
        day = dt.date(1974, 1, 7)
        for i in range(52):
            top = [1, 2, 3, 4, 5] if i < 20 else [2, 1, 3, 4, 5]
            for rk, pid in enumerate(top, 1):
                w.writerow([day.strftime("%Y%m%d"), rk, pid, 100 - rk])
            day += dt.timedelta(days=7)
    return tmp


@pytest.fixture
def mini(tmp_path):
    return write_tour(tmp_path)


def test_tournament_points(mini):
    data = g.compute("atp", str(mini))
    p = {x["name"]: x for x in data["players"]}
    # two Slam wins (8 each) for Ann; finals (4 each) for Bo; semis 2; quarters 1
    assert p["Ann A"]["breakdown"]["grand_slams"] == 16
    assert p["Bo B"]["breakdown"]["grand_slams"] == 8
    assert p["Cy C"]["breakdown"]["grand_slams"] == 4
    assert p["Ed E"]["breakdown"]["grand_slams"] == 2
    assert p["Ann A"]["stats"]["slams_won"] == 2
    assert p["Ann A"]["breakdown"]["masters_1000"] == 4
    assert p["Di D"]["breakdown"]["masters_1000"] == 1


def test_ranking_points_and_pre_ranking_era(mini):
    data = g.compute("atp", str(mini))
    p = {x["name"]: x for x in data["players"]}
    # Hal's 1972 No. 1 row is before official rankings: no ranking points
    assert p.get("Hal H", {"breakdown": {"rankings": 0}})["breakdown"]["rankings"] == 0
    ann = p["Ann A"]
    assert ann["stats"]["weeks_no_1"] == 20
    # career high No. 1 (8) + 20 weeks at No. 1 (2) + year-end No. 2 (4)
    assert ann["breakdown"]["rankings"] == 8 + 2 + 4
    bo = p["Bo B"]
    # career high 2 then 1 (4 + 4 more = 8) + 32 weeks (3) + year-end No. 1 (8)
    assert bo["breakdown"]["rankings"] == 8 + 3 + 8
    assert bo["stats"]["year_end_no_1"] == 1


def test_birth_date_with_unknown_day(mini):
    data = g.compute("atp", str(mini))
    ann = next(x for x in data["players"] if x["name"] == "Ann A")
    assert ann["birth_date"] == "1950-01-01"
    assert ann["race_timeline"][0]["age"] == pytest.approx(19.4, abs=0.1)


def test_timeline_is_cumulative_and_matches_total(mini):
    data = g.compute("atp", str(mini))
    for x in data["players"]:
        pts = [t["cumulative_pts"] for t in x["race_timeline"]]
        assert pts == sorted(pts)
        assert pts[-1] == x["total_points"]
        assert sum(x["breakdown"].values()) == x["total_points"]


def test_quality_bonus(mini):
    # 1974 Slam (1 June): rankings then: No. 1 Bo, 2 Ann, 3 Cy, 4 Di, 5 Ed.
    # Ann beats Di (No. 4) in the SF (+1) and Bo (No. 1) in the final (+2); Bo beats Cy (No. 3) in the SF (+1);
    # Di beats Ed (No. 5) in a QF (+1). 1974 Masters: only the final vs the No. 1 scores (+1 for Ann).
    # 1969 Slam: before rankings existed -> no bonus.
    data = g.compute("atp", str(mini))
    p = {x["name"]: x for x in data["players"]}
    assert p["Ann A"]["breakdown"]["quality_wins"] == 4
    assert p["Bo B"]["breakdown"]["quality_wins"] == 1
    assert p["Di D"]["breakdown"]["quality_wins"] == 1
    assert p["Ann A"]["stats"]["wins_vs_no_1"] == 2
    assert "peak_elo_pts" not in p["Ann A"]["breakdown"]


def test_elo_optional(mini):
    data = g.compute("atp", str(mini), use_elo=True)
    ann = next(x for x in data["players"] if x["name"] == "Ann A")
    assert "peak_elo_pts" in ann["breakdown"] and "peak_elo" in ann["stats"]


def test_no_matches_fails_clearly(tmp_path):
    (tmp_path / "atp").mkdir()
    with pytest.raises(SystemExit):
        g.compute("atp", str(tmp_path))


# ---------- the fictional sample history ------------------------------------------------

@pytest.fixture(scope="module")
def sample(tmp_path_factory):
    import make_sample_data as m
    out = tmp_path_factory.mktemp("sample")
    for t in ("atp", "wta"):
        m.build(t, str(out))
    return {t: g.compute(t, str(out)) for t in ("atp", "wta")}


def test_sample_schema(sample):
    for t, data in sample.items():
        assert data["tour"] == t.upper()
        assert len(data["players"]) > 50
        x = data["players"][0]
        for k in ("id", "name", "country", "birth_date", "active", "total_points", "breakdown", "stats", "race_timeline"):
            assert k in x
        assert len({p["id"] for p in data["players"]}) == len(data["players"])
        json.dumps(data)


def test_sample_greats_on_top(sample):
    # the generator plants six "generational" talents; most of them should lead the table
    for t, data in sample.items():
        top10 = data["players"][:10]
        assert sum(1 for p in top10 if p["stats"]["slams_won"] >= 8) >= 3


# ---------- real data (runs only when the licensed files are present) --------------------

REAL = os.path.join(ROOT, "data", "raw")


@pytest.mark.skipif(not os.path.exists(os.path.join(REAL, "atp", "atp_players.csv")), reason="real ATP data not present")
def test_real_atp_big_three():
    top3 = {p["name"] for p in g.compute("atp", REAL)["players"][:3]}
    assert top3 == {"Novak Djokovic", "Rafael Nadal", "Roger Federer"}


@pytest.mark.skipif(not os.path.exists(os.path.join(REAL, "wta", "wta_players.csv")), reason="real WTA data not present")
def test_real_wta_legends():
    top5 = {p["name"] for p in g.compute("wta", REAL)["players"][:5]}
    assert {"Steffi Graf", "Martina Navratilova", "Serena Williams"} <= top5


# ---------- our own compiled-facts format ----------------------------------------------

def own_fixture(tmp):
    import datetime as dt
    d = tmp / "atp"; d.mkdir(parents=True)
    (d / "players.csv").write_text("name,country,birth_date\nAnn A,DEN,1950-01-15\nBo B,SWE,1951-03-01\nCy C,NOR,\nDi D,FIN,\nEd E,ESP,\n")
    rows = ["year,event,tier,date,round,winner,loser,winner_seed,loser_seed,source",
            # 1969: before rankings -> no quality bonus
            "1969,Big Open,G,1969-06-01,QF,Ann A,Ed E,,,", "1969,Big Open,G,1969-06-01,SF,Ann A,Di D,,,", "1969,Big Open,G,1969-06-01,SF,Bo B,Cy C,,,",
            "1969,Big Open,G,1969-06-01,F,Ann A,Bo B,,,",
            # 1980: Bo is world No. 1; Cy seeded 3
            "1980,Big Open,G,1980-06-01,SF,Ann A,Cy C,2,3,", "1980,Big Open,G,1980-06-01,SF,Bo B,Di D,1,8,",
            "1980,Big Open,G,1980-06-01,F,Ann A,Bo B,2,1,",
            "1980,Masters One,M,1980-08-01,F,Ann A,Bo B,2,1,",
            "1980,City 250,B,1980-09-01,F,Di D,,,,"]
    (d / "results.csv").write_text("\n".join(rows) + "\n")
    (d / "no1.csv").write_text("player,start,end\nBo B,1979-01-01,1980-12-31\nAnn A,1981-01-01,1981-03-25\n")
    (d / "year_end.csv").write_text("year,rank,player\n1980,1,Bo B\n1980,2,Ann A\n")
    (d / "career_high.csv").write_text("player,rank,date\nAnn A,2,1979-05-01\nAnn A,1,1981-01-01\nBo B,1,1979-01-01\n")
    return tmp


def test_own_format(tmp_path):
    import own_data
    data = own_data.compute_own("atp", str(own_fixture(tmp_path)), today=__import__("datetime").date(1982, 1, 1))
    p = {x["name"]: x for x in data["players"]}
    ann, bo = p["Ann A"], p["Bo B"]
    assert ann["breakdown"]["grand_slams"] == 16 and ann["stats"]["slams_won"] == 2
    assert bo["breakdown"]["grand_slams"] == 8
    assert ann["breakdown"]["masters_1000"] == 4
    # quality: 1980 SF vs seed 3 (+1), F vs No. 1 Bo (+2), Masters F vs No. 1 (+1); 1969 nothing
    assert ann["breakdown"]["quality_wins"] == 4 and ann["stats"]["wins_vs_no_1"] == 2
    # rankings: career high 2 then 1 (8), year-end No. 2 (4), 12 weeks at No. 1 (1)
    assert ann["stats"]["weeks_no_1"] == 12
    assert ann["breakdown"]["rankings"] == 8 + 4 + 1
    # Bo: career high 1 (8), year-end 1 (8), 104 weeks (10)
    assert bo["breakdown"]["rankings"] == 8 + 8 + 10
    assert p["Di D"]["breakdown"]["other_titles"] == 1
    for x in data["players"]:
        assert x["race_timeline"][-1]["cumulative_pts"] == x["total_points"] == sum(x["breakdown"].values())
    assert own_data.missing_players("atp", str(tmp_path)) == []
