---
title: "Measurement"
description: "How run(code) was measured against Claude Code with tool search: 82.9% fewer tokens on 10 recorded tasks, the method and its limits, and how `switchboard measure` prices your own setup."
order: 7
section: "Project"
---
Result (2026-12-01): **82.9% fewer tokens enter the context on 10 recorded tasks** (78,848 to 13,456). The stop rule (under 30% means archive switchboard) does not fire.

## Method

- Tasks: 10 chains of 3 to 17 read-only MCP calls (grafana, loki, prometheus, gatus, alertmanager, searxng, exa, context7), mined from real Claude Code session transcripts of this devbox on 2026-12-01 with their exact arguments and results. The recorded data is private and stays out of git (`scratch/`).
- Arm A, Claude Code with tool search: every tool call and its full result enter the context (name, arguments, result text).
- Arm B, code mode: the `run` call (the whole script, with the same arguments) plus the final value it returns. The script is run for real by `scripts/codemode_bench.py` against the recorded results, so the final value is measured, not guessed.
- Tokens are estimated as characters / 4 in both arms. Schema discovery (tool search results, `stubs`) is left out of both.
- Reproduce: `uv run scripts/codemode_bench.py [tasks.json] [scripts_dir]` with your own recorded tasks.

## Per task

| task | question | calls | tool by tool (tokens) | run(code) (tokens) | saving | note |
|---|---|---|---|---|---|---|
| t01 | 9x web_url_read, searxng_web_search | 10 | 15077 | 1346 | 91% | 10 calls in script |
| t02 | web_fetch_exa, 2x web_search_exa, resolve-library-id, 2x query-docs | 6 | 12582 | 1086 | 91% | 6 calls in script |
| t03 | 8x grafana_query_prometheus, alertmanager_list_alerts, 6x grafana_quer | 17 | 9938 | 2805 | 72% | 17 calls in script |
| t04 | gatus_list_endpoint_statuses, alertmanager_list_alerts, 2x grafana_que | 7 | 8684 | 1405 | 84% | 7 calls in script |
| t05 | grafana_list_loki_label_values, 6x grafana_query_loki_logs | 7 | 6320 | 711 | 89% | 7 calls in script |
| t06 | router-actions_list_actions, web_search_exa, web_fetch_exa | 3 | 6039 | 663 | 89% | 3 calls in script |
| t07 | grafana_list_prometheus_metric_names, 12x grafana_query_prometheus | 13 | 6719 | 2521 | 62% | 13 calls in script |
| t08 | grafana_list_loki_label_names, 6x grafana_query_loki_logs | 7 | 4810 | 739 | 85% | 7 calls in script |
| t09 | 5x grafana_query_prometheus, alertmanager_list_alerts, gatus_list_endp | 7 | 4535 | 1114 | 75% | 7 calls in script |
| t10 | grafana_list_prometheus_metric_names, 4x grafana_query_prometheus | 5 | 4144 | 1066 | 74% | 5 calls in script |

**Total: 78848 -> 13456 tokens, saving 82.9%** (estimate chars/4; 10 of 10 tasks measured)

## Limits of this number

- The scripts repeat the calls the model really made, so the call count is the same in both arms. A model working blind in code mode cannot look at a result and change course, and may call more or write a script that fails; failures and retries are not measured.
- Each script returns a digest of every result (count, first three items cut to 200 characters; text cut to 300). That digest size is my choice. The saving stays above 30% as long as the `run` arm totals under about 55,000 tokens on these tasks, four times what it measured.
- The tasks are what this devbox did, mostly log and metric checks. A task whose answer is the whole data gains nothing.
- Claude Code tool search cost is not counted (it favours arm A); the saving also does not count Claude Code's own cap on a large result.

## Measure your own setup

`switchboard measure [config.json]` reads your MCP client config, connects to every server and prints what its tools cost an agent before the first call, against the same tools behind switchboard. Tokens are characters / 4 of name, description and input schema, the same estimate as above. This is a different number from the 82.9% on this page: that one measures `run(code)` over whole tasks; `measure` prices only the tool definitions. The README has a sample and its limits.
