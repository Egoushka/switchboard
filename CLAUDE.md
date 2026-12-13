# switchboard

Notes for agents. The README is held to a fixed section layout by the readme check, so this file carries what is not user-facing.

## Landing

This repo lands directly through the landing service (`land = true` in the workspace `repos.toml`, chargehand `land serve`, D-274): `ws ship` hands the commit to the service, which merges it onto its own main, runs the check once on the merged tree, pushes GitHub (the saved copy) and answers with one verdict; no PR, no rebase turn. A change to a workflow, CODEOWNERS or a guard or secrets-policy path stays a PR (a second reader).
- Check: `uv sync --frozen`, `ruff check .` and `pytest -q` (about 80 s on a loaded box; uv skips the install when `uv.lock` is unchanged). The smoke job needs Docker and runs in CI.
- After a landing GitHub sees an owner push to `main`: `ci` (smoke, lint, tests, image build without push) and `readme` run as after a merge. The image is pushed on a `v*` tag only, so a landing publishes nothing.
- Gotcha: `tests/test_main.py` starts the server in a subprocess and waits 10 s; on a box under heavy load it can time out. Rerun, do not widen the guard.
