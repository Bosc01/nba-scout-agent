# Eval Scorecard

Dated, reproducible identity evals for the scout agent, run with
`cd backend && python -m evals.run_evals` against the ground-truth
roster in `backend/evals/roster.json`. A **wrong-player** result means
the agent reported a different person than asked. A team is right only if
the report names the team the player is on now. An earlier team counts as
**past**. Runs before 2026-12-24 also accepted earlier teams as right, so
their team columns cannot be compared with later ones.

## Run history

| Date (UTC) | Model | Players | Wrong player | Team right / past / wrong / missing | Refused | Errors | Mean latency | Mean completeness |
|---|---|---|---|---|---|---|---|---|
| 2026-09-02 08:35 | claude-sonnet-4-6 | 8 | **0** | 7 / 1 / 0 (old check) | -- | 0 | 35.6s | 0.855 |
| 2026-10-22 17:41 | claude-sonnet-4-6 | 8 | **0** | 7 / 1 / 0 (old check) | 0 | 0 | 28.9s | 0.921 |
| 2026-10-22 17:51 | claude-sonnet-4-6 | 8 | **0** | 8 / 0 / 0 (old check) | 0 | 0 | 30.3s | 0.895 |
| 2026-12-25 03:33 | claude-sonnet-4-6 | 19 | **0** | 11 / 1 / 1 / 2 | 2 | 0 | 27.9s | 0.817 |
| 2026-12-25 03:45 | claude-sonnet-4-6 | 19 | **0** | 17 / 0 / 0 / 0 | 0 | 0 | 28.6s | 0.892 |
| 2026-12-25 12:55 | claude-sonnet-4-6 | 19 | **0** | 17 / 0 / 0 / 0 | 0 | 0 | 29.2s | 0.898 |
| 2026-12-25 13:07 | claude-sonnet-4-6 | 19 | **0** | 17 / 0 / 0 / 0 | 0 | 0 | 30.5s | 0.906 |
| 2026-12-25 13:13 | claude-sonnet-4-6 | 8 | **0** | 8 / 0 / 0 / 0 | 0 | 0 | 27.7s | 0.901 |
| 2026-12-26 06:16 | claude-sonnet-5-5 | 19 | **0** | 17 / 0 / 0 / 0 | 0 | 0 | 19.5s | 0.887 |
| 2026-12-26 06:23 | claude-sonnet-5-5 | 19 | **0** | 17 / 0 / 0 / 0 | 0 | 0 | 19.7s | 0.884 |
| 2026-12-26 06:31 | claude-sonnet-5-5 | 19 | **0** | 17 / 0 / 0 / 0 | 0 | 0 | 19.3s | 0.922 |

## Latest run detail (2026-12-26 06:31)

| Player | Reported team | Season | Team check | Confidence | Completeness | Latency |
|---|---|---|---|---|---|---|
| Jordan Pope | Texas A&M | 2026-27 | match | 0.5 | 0.895 | 17.63s |
| Cameron Boozer | Memphis Grizzlies | 2026-27 | match | 0.6 | 0.947 | 23.59s |
| Cayden Boozer | Duke | 2026-27 | match | 0.6 | 0.895 | 17.3s |
| AJ Dybantsa | Washington Wizards | 2026-27 | match | 0.6 | 0.947 | 17.08s |
| Darryn Peterson | Utah Jazz | 2026-27 | match | 0.6 | 0.947 | 17.15s |
| Nate Ament | Milwaukee Bucks | 2026-27 | match | 0.6 | 0.947 | 17.54s |
| Braden Smith | Indiana Pacers | 2026-27 | match | 0.45 | 0.947 | 23.92s |
| Xaivian Lee | Gonzaga | 2026-27 | match | 0.45 | 0.895 | 18.45s |
| Tucker DeVries | Indiana | 2025-26 | unscored | 0.5 | 0.895 | 17.35s |
| Cooper Flagg | Dallas Mavericks | 2026-27 | match | 0.6 | 0.947 | 20.15s |
| Dylan Harper | San Antonio Spurs | 2026-27 | match | 0.6 | 0.947 | 20.23s |
| VJ Edgecombe | Philadelphia 76ers | 2026-27 | match | 0.6 | 0.947 | 19.83s |
| Kon Knueppel | Charlotte Hornets | 2026-27 | match | 0.5 | 0.947 | 20.28s |
| Kasparas Jakucionis | Milwaukee Bucks | 2026-27 | match | 0.6 | 0.947 | 20.89s |
| Egor Demin | Brooklyn Nets | 2026-27 | match | 0.6 | 0.947 | 20.99s |
| Kam Jones | Milwaukee Bucks | 2026-27 | match | 0.3 | 0.789 | 23.13s |
| Hunter Sallis | PHI | 2025-26 | unscored | 0.5 | 0.842 | 19.7s |
| Jalen Williams | Oklahoma City Thunder | 2026-27 | match | 0.6 | 0.947 | 22.85s |
| Victor Wembanyama | San Antonio Spurs | 2026-27 | match | 0.7 | 0.947 | 9.05s |
