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

## Latest run detail (2026-12-25 13:07)

| Player | Reported team | Season | Team check | Confidence | Completeness | Latency |
|---|---|---|---|---|---|---|
| Jordan Pope | Texas A&M | 2026-27 | match | 0.45 | 0.895 | 26.74s |
| Cameron Boozer | Memphis Grizzlies | 2026-27 | match | 0.62 | 0.895 | 34.79s |
| Cayden Boozer | Duke | 2026-27 | match | 0.52 | 0.895 | 27.35s |
| AJ Dybantsa | Washington Wizards | 2026-27 | match | 0.62 | 0.895 | 28.67s |
| Darryn Peterson | Utah Jazz | 2026-27 | match | 0.62 | 0.895 | 28.56s |
| Nate Ament | Milwaukee Bucks | 2026-27 | match | 0.62 | 0.895 | 28.48s |
| Braden Smith | Indiana Pacers | 2026-27 | match | 0.62 | 0.895 | 29.7s |
| Xaivian Lee | Gonzaga | 2026-27 | match | 0.45 | 0.895 | 27.6s |
| Tucker DeVries | Indiana | 2025-26 | unscored | 0.45 | 0.895 | 28.98s |
| Cooper Flagg | Dallas Mavericks | 2026-27 | match | 0.72 | 0.947 | 33.16s |
| Dylan Harper | San Antonio Spurs | 2026-27 | match | 0.72 | 0.947 | 32.97s |
| VJ Edgecombe | Philadelphia 76ers | 2026-27 | match | 0.62 | 0.947 | 32.83s |
| Kon Knueppel | Charlotte Hornets | 2026-27 | match | 0.55 | 0.947 | 31.39s |
| Kasparas Jakucionis | Milwaukee Bucks | 2026-27 | match | 0.62 | 0.895 | 31.51s |
| Egor Demin | Brooklyn Nets | 2026-27 | match | 0.52 | 0.947 | 25.99s |
| Kam Jones | Milwaukee Bucks | 2026-27 | match | 0.25 | 0.842 | 34.64s |
| Hunter Sallis | Philadelphia 76ers | 2025-26 | unscored | 0.52 | 0.842 | 30.99s |
| Jalen Williams | Oklahoma City Thunder | 2026-27 | match | 0.35 | 0.895 | 33.01s |
| Victor Wembanyama | San Antonio Spurs | 2026-27 | match | 0.72 | 0.947 | 31.63s |
