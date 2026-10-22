# Eval Scorecard

Dated, reproducible identity evals for the scout agent, run with
`cd backend && python -m evals.run_evals` against the ground-truth
roster in `backend/evals/roster.json`. A **wrong-player** result means
the agent reported a different person than asked. A **team mismatch**
is flagged for human review (roster aliases can go stale after trades).

## Run history

| Date (UTC) | Players | Wrong player | Team match / review / missing | Refused | Errors | Mean latency | Mean completeness |
|---|---|---|---|---|---|---|---|
| 2026-09-02 08:35 | 8 | **0** | 7 / 1 / 0 | -- | 0 | 35.6s | 0.855 |
| 2026-10-22 17:41 | 8 | **0** | 7 / 1 / 0 | 0 | 0 | 28.9s | 0.921 |

## Latest run detail (2026-10-22 17:41)

| Player | Reported team | Season | Team check | Confidence | Completeness | Latency |
|---|---|---|---|---|---|---|
| Jordan Pope | Texas A&M | 2025-26 | match | 0.52 | 0.895 | 28.99s |
| Cameron Boozer | Memphis Grizzlies | 2025-26 | mismatch | 0.72 | 0.737 | 32.97s |
| Cayden Boozer | Duke | 2025-26 | match | 0.52 | 0.895 | 28.4s |
| AJ Dybantsa | BYU Cougars | 2025-26 | match | 0.82 | 1.0 | 27.67s |
| Darryn Peterson | Kansas (College) / Utah Jazz (NBA) | 2025-26 | match | 0.82 | 1.0 | 28.55s |
| Nate Ament | Tennessee Volunteers | 2025-26 | match | 0.78 | 0.947 | 27.61s |
| Braden Smith | Purdue Boilermakers | 2025-26 | match | 0.72 | 1.0 | 27.93s |
| Xaivian Lee | Gonzaga (formerly Florida, Princeton) | 2025-26 | match | 0.52 | 0.895 | 29.38s |
