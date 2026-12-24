# Eval Scorecard

Dated, reproducible identity evals for the scout agent, run with
`cd backend && python -m evals.run_evals` against the ground-truth
roster in `backend/evals/roster.json`. A **wrong-player** result means
the agent reported a different person than asked. A **team mismatch**
is flagged for human review (roster aliases can go stale after trades).

## Run history

| Date (UTC) | Model | Players | Wrong player | Team match / review / missing | Refused | Errors | Mean latency | Mean completeness |
|---|---|---|---|---|---|---|---|---|
| 2026-09-02 08:35 | claude-sonnet-4-6 | 8 | **0** | 7 / 1 / 0 | -- | 0 | 35.6s | 0.855 |
| 2026-10-22 17:41 | claude-sonnet-4-6 | 8 | **0** | 7 / 1 / 0 | 0 | 0 | 28.9s | 0.921 |
| 2026-10-22 17:51 | claude-sonnet-4-6 | 8 | **0** | 8 / 0 / 0 | 0 | 0 | 30.3s | 0.895 |

## Latest run detail (2026-10-22 17:51)

| Player | Reported team | Season | Team check | Confidence | Completeness | Latency |
|---|---|---|---|---|---|---|
| Jordan Pope | Texas Longhorns | 2025-26 | match | 0.52 | 0.895 | 26.8s |
| Cameron Boozer | Duke Blue Devils (College) / Memphis Grizzlies (NBA) | 2025-26 | match | 0.82 | 0.947 | 38.85s |
| Cayden Boozer | Duke Blue Devils | 2025-26 | match | 0.38 | 0.684 | 28.97s |
| AJ Dybantsa | BYU Cougars | 2025-26 | match | 0.82 | 0.895 | 28.91s |
| Darryn Peterson | Kansas (College) / Utah Jazz (NBA, drafted #2 overall 2026) | 2025-26 | match | 0.82 | 0.947 | 30.48s |
| Nate Ament | Tennessee Volunteers | 2025-26 | match | 0.78 | 0.947 | 27.2s |
| Braden Smith | Purdue Boilermakers | 2025-26 | match | 0.62 | 0.895 | 27.5s |
| Xaivian Lee | Florida Gators | 2025-26 | match | 0.62 | 0.947 | 33.63s |
