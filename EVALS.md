# Eval Scorecard

Dated, reproducible identity evals for the scout agent, run with
`cd backend && python -m evals.run_evals` against the ground-truth
roster in `backend/evals/roster.json`. A **wrong-player** result means
the agent reported a different person than asked. A team is right only if
the report names the team the player is on now. An earlier team counts as
**past**. Runs before 2026-12-24 also accepted earlier teams as right, so
their team columns cannot be compared with later ones.

## Run history

| Date (UTC) | Players | Wrong player | Team right / past / wrong / missing | Refused | Errors | Mean latency | Mean completeness |
|---|---|---|---|---|---|---|---|
| 2026-09-02 08:35 | 8 | **0** | 7 / 1 / 0 (old check) | -- | 0 | 35.6s | 0.855 |
| 2026-10-22 17:41 | 8 | **0** | 7 / 1 / 0 (old check) | 0 | 0 | 28.9s | 0.921 |
| 2026-10-22 17:51 | 8 | **0** | 8 / 0 / 0 (old check) | 0 | 0 | 30.3s | 0.895 |
| 2026-12-25 03:33 | 19 | **0** | 11 / 1 / 1 / 2 | 2 | 0 | 27.9s | 0.817 |
| 2026-12-25 03:45 | 19 | **0** | 17 / 0 / 0 / 0 | 0 | 0 | 28.6s | 0.892 |
| 2026-12-25 12:55 | 19 | **0** | 17 / 0 / 0 / 0 | 0 | 0 | 29.2s | 0.898 |
| 2026-12-25 13:07 | 19 | **0** | 17 / 0 / 0 / 0 | 0 | 0 | 30.5s | 0.906 |
| 2026-12-25 13:13 | 8 | **0** | 8 / 0 / 0 / 0 | 0 | 0 | 27.7s | 0.901 |

## Latest run detail (2026-12-25 13:13)

| Player | Reported team | Season | Team check | Confidence | Completeness | Latency |
|---|---|---|---|---|---|---|
| Jordan Pope | Texas A&M | 2026-27 | match | 0.52 | 0.895 | 27.0s |
| Cameron Boozer | Memphis Grizzlies | 2026-27 | match | 0.72 | 0.895 | 32.01s |
| Cayden Boozer | Duke | 2026-27 | match | 0.52 | 0.947 | 28.33s |
| AJ Dybantsa | Washington Wizards | 2026-27 | match | 0.72 | 0.895 | 26.55s |
| Darryn Peterson | Utah Jazz | 2026-27 | match | 0.65 | 0.895 | 26.82s |
| Nate Ament | Milwaukee Bucks | 2026-27 | match | 0.62 | 0.895 | 27.15s |
| Braden Smith | Indiana Pacers | 2026-27 | match | 0.62 | 0.895 | 26.3s |
| Xaivian Lee | Gonzaga | 2026-27 | match | 0.55 | 0.895 | 27.81s |
