# NBA Scout Agent

[![CI](https://github.com/Bosc01/nba-scout-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/Bosc01/nba-scout-agent/actions/workflows/ci.yml)

Scouting reports for college and international basketball prospects. Type a
player's name and an agent built on Claude researches them across six sources
and writes a report with stats, strengths and weaknesses, an NBA comparison,
a confidence score, and a list of the pages it used. It is live at
[nbascout.app](https://nbascout.app).

In 285 test runs, it wrote about the wrong player 0 times
([how that is measured](#how-i-know-it-works)).

![A saved report on Cameron Boozer: stats, measurements, strengths, and weaknesses](docs/example-report.png)

*A report saved on December 26, 2026. The site has six of them that open without a wait.*

## Why

Thousands of college and international players never get a real look from a
professional scout, because scouting is expensive and human attention runs
out. The data on most of them already exists. Nobody has the time to pull it
together.

## How it works

The agent runs a tool-use loop instead of a single prompt. It decides which
source to check next based on what it has found so far, so a Euroleague
player and a freshman at Duke take different paths through the tools:

| Source | Used for |
|---|---|
| Basketball Reference | Bio and recent per-game stats |
| Sports Reference (college) | NCAA stats |
| ESPN | Fallback when college shooting splits are missing |
| Euroleague | European club stats |
| FIBA | International player profiles |
| Web search | Wingspan and context the stat sites do not carry |

Reports stream to the browser as the agent works, so the user watches each
phase instead of staring at a spinner. Finished reports are cached in three
layers: in memory for repeat requests, Redis across instances, and Supabase
for persistence.

## How I know it works

The hardest failure for a scouting agent is reporting the wrong person: two
players with similar names, or a twin. `backend/evals` runs the live agent
against a ground-truth roster and writes a dated scorecard to `EVALS.md`. A
team is right only if it is where the player is now, and each current team in
the roster names the page it was checked against. Two runs on the same 19
players, on 24 December 2026:

| Run | Wrong player | Current team right | Refused | Mean completeness | Mean latency | Cost |
|---|---|---|---|---|---|---|
| Before the fix (ab3b578) | **0** | 11 of 17 | 2 | 0.817 | 27.9 s | $0.77 |
| After the fix (d66a095) | **0** | 17 of 17 | 0 | 0.892 | 28.6 s | $0.78 |

Two of the 19 have no confirmed current team, so their team is not scored.
The two refused players count as not right. The first run showed three bugs:

- The college scraper read the "High School" line as the player's team.
- Names with accents, such as Egor Dëmin, never matched, so the agent refused.
- The searches still asked about the 2025-26 season and the 2026 draft.

Three more runs on 25 December 2026 had 0 wrong players, and the right team for
every player with a confirmed one: 17 of 17, 17 of 17, and 8 of 8 in a shorter
run.

On 26 December 2026 the agent moved from Sonnet 4.6 to Sonnet 5.5. The same 19
players, last run before the move and last run after it:

| Model | Wrong player | Current team right | Refused | Mean completeness | Mean latency | Cost |
|---|---|---|---|---|---|---|
| Sonnet 4.6 (4d1cc53) | **0** | 17 of 17 | 0 | 0.906 | 30.5 s | $0.78 |
| Sonnet 5.5 (8bae9e8) | **0** | 17 of 17 | 0 | 0.922 | 19.3 s | $0.62 |

The four 19-player runs on Sonnet 4.6 took 27.9 s to 30.5 s on average, and the three
on Sonnet 5.5 took 19.3 s to 19.7 s, with 17 of 17 teams right each time.
Completeness went up because the age now comes from the birth date on the
player's page. Before that the model guessed it, and was a year off for three
players in that Sonnet 4.6 run. In all, 285 player runs have named the wrong person 0 times.

The scorecard also checks the writing. `backend/evals/number_check.py` finds
every number in a report's sentences that no tool returned, so a made-up
statistic shows up as a count and with its sentence. It cannot tell whether a
real number is attached to the wrong thing. The first seven
runs that had it, on 26 December 2026, checked 1,831 numbers and found 0 that no
tool returned.

Reading the first of those runs by hand still found two mistakes, both fixed before the
merge. A player with one minute of play showed a PER of 100.1, so advanced stats
are now hidden below 100 minutes. And a search for Kam Jones of the Milwaukee
Bucks also returned the college page of Kamari Jones. A college page that shows a
season the player spent in the NBA is now dropped before the model reads it.

Until then the web search was almost useless. Its package was locked to Bing,
which matched one word of a name: a search for Victor Wembanyama returned an
insurance company. A test of seven engines with 16 searches each showed that
Yahoo answers best, so the agent asks it first. It now keeps only pages that name
the player and come from a site that the report may list as a source. That also
filled in the wingspan, which had been empty in every report: 12 to 14 of 19
players in three runs. The engine does not always answer, though: a run of 6
players right after them found only 1. So a wingspan that was found once is kept with its
source in the saved report, and later reports on that player reuse it. A wingspan counts only when the player's full
name is in the same sentence or in the page's address, because one article gave
the wingspan of Mark Williams on a page about Jalen Williams.

Reading those reports line by line found two more bugs, both fixed:

- Of 19 reports, 12 listed a page that was not about the player. A search for
  Jordan Pope had also returned the country Jordan. In the next run, none did.
- The agent saw only the newest season, so an injured second-year player with
  one game looked unproven. It now gets the earlier seasons too.

One run per player is a small sample, and rosters go stale, so the scorecard
lists every past run. Runs before 24 December 2026 also accepted an earlier
college or team as right, and cannot be compared with these. In October, a
live check had found the college scraper returning a different Cameron Boozer,
from the 1994-95 season. The lookup now skips same-name players from past
eras.

The confidence score is deliberately conservative. A report that says "I am
not sure about this" is more useful to a scout than one that sounds certain
and is wrong, so confidence tracks how complete the data actually is.

## Security

Every scraper request goes through `tools/urlguard.py`. Hostnames must match
an explicit allowlist (exact or dot-suffix match, never a substring check),
literal IP addresses are rejected, and redirects are followed by hand with
each hop re-checked. A naive `"espn.com" in url` check would let a crafted
URL reach internal addresses, so the guard exists to stop that.

## Design decisions

- **Tool use over one big prompt.** The agent changes its research plan based
  on what data exists for a given player. A fixed prompt cannot do that.
- **Agent over XGBoost.** A trained model would give one static number. For
  this use case, a report a scout can read and check matters more than a
  slightly better accuracy figure.
- **Honest confidence.** Uncertainty stated plainly beats false confidence.

## Stack

Python, FastAPI, Claude API (tool use), React, Tailwind, Redis, Supabase,
with the backend on Render and the frontend on Vercel.

## Local setup

Backend:

    cd backend && pip install -r requirements.txt
    cp .env.example .env  # add your ANTHROPIC_API_KEY
    uvicorn main:app --reload

Frontend:

    cd frontend && npm install && npm run dev

## Configuration

- `VITE_API_URL` is the backend URL the frontend calls. It defaults to
  `http://localhost:8000` for local development. Production builds must set
  it to the deployed API origin, or every request will point at localhost.
- Backend environment variables are documented in `backend/.env.example`.
  Everything except `ANTHROPIC_API_KEY` is optional; each feature turns into a
  no-op when its variable is missing.

## Database migrations

SQL migrations live in `backend/db/migrations/`, ordered by prefix. Run them
once in the Supabase SQL editor before enabling the report cache and search
history:

    backend/db/migrations/000_report_cache.sql
    backend/db/migrations/001_search_history.sql

## Evals

    cd backend && python -m evals.run_evals --limit 19

Each player is one real agent run (about $0.03), so the
GitHub Actions `Evals` workflow is manual-trigger only and needs the
`ANTHROPIC_API_KEY` repository secret. The evals never touch the deployed
service.

## Measuring accuracy

Every report is a prediction. The agent logs each one, refuses when its
data cannot be trusted, and a calibration report checks whether stated
confidence matches how often reports turn out right.

### Prediction log

Every freshly generated report writes one row to a SQLite file, by
default `backend/data/predictions.db` (set `PREDICTION_LOG_PATH` to move
it). Cache hits are not logged again. Each row holds the searched name,
the claimed player, team, season and draft projection, the confidence,
the model, a hash of the system prompt, the deployed commit, the fetch
time of every source, and the full report JSON. Point
`PREDICTION_LOG_PATH` at a mounted disk, or the log resets on every
deploy.

To look at it directly:

    sqlite3 backend/data/predictions.db "SELECT id, searched_name, team, season, confidence FROM predictions"

### Refusing stale or missing data

The agent refuses to produce a report, and says why, when no stats source
returned data, when the stats were fetched more than `MAX_DATA_AGE_HOURS`
ago (default 24) or at an unknown time, or when the stats or the report
describe a season that started before last calendar year. One fresh
source is enough. Cached reports older than the same limit are
regenerated instead of served. Refusals show up as `refused_requests` in
`/metrics`, separate from failures, and `/compare` returns HTTP 422 with
the reason.

### Scoring results

Each report is scored on two claims:

- **identity**: the right player, the right team, and a current season.
- **draft**: the projected round tier against the actual draft.
  "Too Early To Project" is an abstention and is never scored.

From `backend/`:

    python -m evals.resolve                       # identity, from evals/roster.json
    python -m evals.resolve --template todo.csv   # export unresolved claims
    python -m evals.resolve --csv todo.csv        # apply hand-entered results

Identity is scored automatically for players on the eval roster. A team
that matches no roster alias is listed for review instead of being marked
a miss. Everything else goes through the CSV: fill in `actual` (a team,
or a pick number 1 to 60, `undrafted`, or a tier) and the script computes
hit or miss, or set `hit` to 1 or 0 yourself. One invalid row rejects the
whole file. A claim with no result is unresolved, never a miss.

### Calibration report

    python -m evals.calibration

For each claim type it prints, per confidence bucket, the number of
claims, the actual hit rate, the mean stated confidence, and the gap
between them, followed by the overall hit rate and the Brier score.

**Sample output from fake data.** The numbers below come from running
the command against a synthetic database of 80 made-up identity claims,
generated to be overconfident by about 8 points. They describe no real
player and say nothing about the agent's real accuracy.

    gap = stated minus actual, in points; positive means overconfident

    identity: 80 resolved claims
      confidence  claims  hit rate   stated     gap
      under 50        29     41.4%    37.2%    -4.2
      50-59           14     42.9%    54.0%   +11.1  (too few to judge)
      60-69           13     61.5%    64.8%    +3.3  (too few to judge)
      70-79            9     77.8%    73.0%    -4.8  (too few to judge)
      80+             15     73.3%    86.7%   +13.4  (too few to judge)
      overall hit rate 55.0% (44 of 80)
      Brier score 0.227 (lower is better; always predicting 55.0% would score 0.247)

A positive gap means the agent claims more confidence than it earns. The
Brier score is the mean squared distance between stated confidence and
the outcome; a useful confidence number has to beat the score of always
predicting the overall hit rate. Buckets with fewer than 20 claims are
flagged because their hit rates are mostly noise.

## Tests

    cd backend && pip install -r requirements-dev.txt
    python -m pytest tests/ -q     # 235 tests
    ruff check .

CI runs ruff, the 235 tests, and the frontend build on every push and pull
request.
