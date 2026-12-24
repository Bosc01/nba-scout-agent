# NBA Scout Agent

Scouting reports for college and international basketball prospects. Type a
player's name and an agent built on Claude researches them across six sources
and writes a report with stats, strengths and weaknesses backed by evidence,
an NBA comparison, a confidence score, and a citation for every claim.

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
against a ground-truth roster and writes a dated scorecard to `EVALS.md`. Runs
on 8 players including the Boozer twins:

| Run | Wrong player | Team matches | Flagged for review | Mean completeness | Mean latency |
|---|---|---|---|---|---|
| First (2026-09-02) | **0** | 7 of 8 | 1 | 0.855 | 35.6 s |
| Latest (2026-10-22) | **0** | 8 of 8 | 0 | 0.895 | 30.3 s |

The flag in the first run was a team the roster did not expect, which is
exactly what the review step is for: rosters go stale when players transfer
or turn pro. Before the latest run, a live check found the college scraper
returning a different Cameron Boozer, from the 1994-95 season, as current
data. The lookup now skips same-name players from past eras.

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

Python, FastAPI, Claude or OpenAI API (tool use), React, Tailwind, Redis,
Supabase, deployed on Render.

## Local setup

Backend:

    cd backend && pip install -r requirements.txt
    cp .env.example .env  # add OPENAI_API_KEY or ANTHROPIC_API_KEY
    uvicorn main:app --reload

Frontend:

    cd frontend && npm install && npm run dev

## Configuration

- `VITE_API_URL` is the backend URL the frontend calls. It defaults to
  `http://localhost:8000` for local development. Production builds must set
  it to the deployed API origin, or every request will point at localhost.
- Backend environment variables are documented in `backend/.env.example`.
  One model key is required: `OPENAI_API_KEY` or `ANTHROPIC_API_KEY`. When both
  are set, OpenAI is used. Everything else is optional; each feature turns into
  a no-op when its variable is missing.

## Database migrations

SQL migrations live in `backend/db/migrations/`, ordered by prefix. Run them
once in the Supabase SQL editor before enabling the report cache and search
history:

    backend/db/migrations/000_report_cache.sql
    backend/db/migrations/001_search_history.sql

## Evals

    cd backend && python -m evals.run_evals --limit 8

Each player is one real, paid agent run, so the GitHub Actions `Evals` workflow
is manual-trigger only and needs one of the two model keys as a repository
secret. The evals never touch the deployed service. The scorecard names the
model behind each run. Every run so far used Claude Sonnet 4.6, so those numbers
say nothing about the OpenAI model yet.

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
time of every source, and the full report JSON. On Railway, point
`PREDICTION_LOG_PATH` at a mounted volume or the log resets on every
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
    python -m pytest tests/ -q     # 97 tests
    ruff check .

CI runs ruff, the 97 tests, and the frontend build on every push and pull
request.
