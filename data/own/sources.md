# Racket GOAT – sources and rules for the compiled data

Compiled Dec 2026 by Racket GOAT from public records. No third-party tennis database was copied
(Jeff Sackmann / Tennis Abstract data and its mirrors are NOT used: CC BY-NC-SA, non-commercial).

## Main sources
- Season results: English Wikipedia season pages ("<year> Grand Prix (tennis)", "<year> ATP Tour", "<year> WTA Tour",
  Virginia Slims circuit pages) and tournament / Grand Slam singles pages. The `source` column of every row has the URL.
- Pre-1968 Slam finals: Wikipedia lists of champions for each Slam. Legends (pre-1968 Slam SF/QF, men's pro majors):
  the players' Wikipedia pages.
- World No. 1 spells, year-end top 5, career highs: Wikipedia lists, ATP media guide (2026), ATP "All-time top 10" PDF,
  wtatennis.com / atptour.com news. Historic No. 1 before computer rankings: Wikipedia "World number 1 ranked
  male/female tennis players" (experts' lists, e.g. Lance Tingay).
- Current top 150 (active players): live rankings pasted by Néstor, 8 Dec 2026.
- Birth dates / countries: Wikipedia player infoboxes (players/*.csv via dob/ batches).
- Rows marked "Google AI answer via Néstor ... TO VERIFY": 2026 autumn runners-up/semi-finalists, 1980 Masters SF,
  1970 Canada SF, 1981 Monte Carlo, 1977 Dec AO QF, 1978 AO women SF/QF, March 1986 VS Championships SF. Check these.

## Rules
- 1977 had two Australian Opens (January and December); 1978 AO was played 25 Dec 1978 – 3 Jan 1979 and counts for 1978;
  no Australian Open in 1986 (moved back to January 1987).
- Year-end championship played in January counts for the previous season (1979 and 1980 Masters).
- 1970-71 Masters were round robin: champion and runner-up score as W and F.
- 1981 Monte Carlo final abandoned (rain): no champion, both finalists score as runner-up.
- 2020 ranking freeze: No. 1 weeks not counted (Djokovic 2020-03-23..2020-08-23, Barty 2020-03-16..2020-08-02).
- Names: one name per player (aliases.csv maps maiden/married names and spellings).
- Country: the nation a player represented in their best years (e.g. Lendl TCH, Seles YUG, Segura ECU, Drobný EGY);
  West Germany shown as GER.
- Active: current top 150 (current_top.csv) plus active_extra.csv (injured players, e.g. Jack Draper).
