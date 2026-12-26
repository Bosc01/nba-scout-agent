# Eval Scorecard

Dated, reproducible identity evals for the scout agent, run with
`cd backend && python -m evals.run_evals` against the ground-truth
roster in `backend/evals/roster.json`. A **wrong-player** result means
the agent reported a different person than asked. A team is right only if
the report names the team the player is on now. An earlier team counts as
**past**. Runs before 2026-12-24 also accepted earlier teams as right, so
their team columns cannot be compared with later ones.

The last column counts the numbers in the written sentences that no tool
returned. A number that the model worked out itself, such as a difference
between two seasons, counts too. Single digits and years are not checked.

## Run history

| Date (UTC) | Model | Players | Wrong player | Team right / past / wrong / missing | Refused | Errors | Mean latency | Mean completeness | Numbers not in the data |
|---|---|---|---|---|---|---|---|---|---|
| 2026-09-02 08:35 | claude-sonnet-4-6 | 8 | **0** | 7 / 1 / 0 (old check) | -- | 0 | 35.6s | 0.855 | -- |
| 2026-10-22 17:41 | claude-sonnet-4-6 | 8 | **0** | 7 / 1 / 0 (old check) | 0 | 0 | 28.9s | 0.921 | -- |
| 2026-10-22 17:51 | claude-sonnet-4-6 | 8 | **0** | 8 / 0 / 0 (old check) | 0 | 0 | 30.3s | 0.895 | -- |
| 2026-12-25 03:33 | claude-sonnet-4-6 | 19 | **0** | 11 / 1 / 1 / 2 | 2 | 0 | 27.9s | 0.817 | -- |
| 2026-12-25 03:45 | claude-sonnet-4-6 | 19 | **0** | 17 / 0 / 0 / 0 | 0 | 0 | 28.6s | 0.892 | -- |
| 2026-12-25 12:55 | claude-sonnet-4-6 | 19 | **0** | 17 / 0 / 0 / 0 | 0 | 0 | 29.2s | 0.898 | -- |
| 2026-12-25 13:07 | claude-sonnet-4-6 | 19 | **0** | 17 / 0 / 0 / 0 | 0 | 0 | 30.5s | 0.906 | -- |
| 2026-12-25 13:13 | claude-sonnet-4-6 | 8 | **0** | 8 / 0 / 0 / 0 | 0 | 0 | 27.7s | 0.901 | -- |
| 2026-12-26 06:16 | claude-sonnet-5-5 | 19 | **0** | 17 / 0 / 0 / 0 | 0 | 0 | 19.5s | 0.887 | -- |
| 2026-12-26 06:23 | claude-sonnet-5-5 | 19 | **0** | 17 / 0 / 0 / 0 | 0 | 0 | 19.7s | 0.884 | -- |
| 2026-12-26 06:31 | claude-sonnet-5-5 | 19 | **0** | 17 / 0 / 0 / 0 | 0 | 0 | 19.3s | 0.922 | -- |
| 2026-12-26 09:56 | claude-sonnet-5-5 | 19 | **0** | 17 / 0 / 0 / 0 | 0 | 0 | 21.2s | 0.922 | 0 of 294 |
| 2026-12-26 10:04 | claude-sonnet-5-5 | 19 | **0** | 17 / 0 / 0 / 0 | 0 | 0 | 18.8s | 0.928 | 0 of 281 |
| 2026-12-26 10:11 | claude-sonnet-5-5 | 19 | **0** | 17 / 0 / 0 / 0 | 0 | 0 | 18.8s | 0.928 | 0 of 287 |
| 2026-12-26 20:54 | claude-sonnet-5-5 | 19 | **0** | 17 / 0 / 0 / 0 | 0 | 0 | 19.6s | 0.964 | 0 of 287 |
| 2026-12-26 21:02 | claude-sonnet-5-5 | 19 | **0** | 17 / 0 / 0 / 0 | 0 | 0 | 19.3s | 0.964 | 0 of 300 |
| 2026-12-26 21:10 | claude-sonnet-5-5 | 19 | **0** | 17 / 0 / 0 / 0 | 0 | 0 | 19.1s | 0.961 | 0 of 278 |
| 2026-12-26 21:21 | claude-sonnet-5-5 | 6 | **0** | 6 / 0 / 0 / 0 | 0 | 0 | 18.3s | 0.939 | 0 of 104 |

## Latest run detail (2026-12-26 21:21)

| Player | Reported team | Season | Team check | Confidence | Completeness | Latency |
|---|---|---|---|---|---|---|
| Jordan Pope | Texas A&M | 2026-27 | match | 0.6 | 0.895 | 17.49s |
| Cameron Boozer | Memphis Grizzlies | 2026-27 | match | 0.75 | 0.947 | 23.11s |
| Cayden Boozer | Duke | 2026-27 | match | 0.7 | 0.895 | 17.23s |
| AJ Dybantsa | Washington Wizards | 2026-27 | match | 0.8 | 0.947 | 17.07s |
| Darryn Peterson | Utah Jazz | 2026-27 | match | 0.8 | 0.947 | 17.35s |
| Nate Ament | Milwaukee Bucks | 2026-27 | match | 0.85 | 1.0 | 17.45s |
