# Racket GOAT – GOAT rankings data

Our own dataset: public tournament and ranking facts compiled by Racket GOAT (no third-party database).

- `data/own/<tour>/` – players.csv, results.csv, no1.csv, year_end.csv, career_high.csv, sources.md (format in scripts/own_data.py)
- `scripts/build_goat_data.py --format own` – builds public/data/atp_goat.json and wta_goat.json
- Points: tournament results + ranking milestones + a small quality bonus (wins over the world No. 1 / top-5 seeds in late rounds)
- `--format sackmann` + `--elo` – optional engine for a full match database (only with the licence holder's permission)
- `scripts/make_sample_data.py` – fictional players for testing
- `tests/` – python -m pytest -q tests
- `.github/workflows/update-goat.yml` – rebuilds the JSON when the CSVs change
