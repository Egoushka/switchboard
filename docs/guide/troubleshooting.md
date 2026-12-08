---
title: "Troubleshooting"
description: "Fix the failures switchboard really reports: a config error at start, 401, unknown tool, expired approvals, oversized results, and refused scripts."
order: 8
section: "Guides"
---

Every message below comes from the source, so you can search for it. Run `docker logs <container>` first: switchboard logs to stderr, and audit lines for writes are JSON on the `switchboard.audit` logger ([Approve writes on your phone](approvals.md#read-the-audit-log)).

## The process stops at start with a `ConfigError`

switchboard reads its config once, from `SWITCHBOARD_CONFIG` (default `/config/config.yaml`), and refuses to start on a problem. The error names the key. The messages ([config.py](../../src/switchboard/config.py)) are:

| message | cause |
|---|---|
| `<where>: unknown key(s) [...]` | a key the config does not define, at any level |
| `<where>: missing key(s) [...]` | a required key is absent |
| `<where>: env var NAME is not set` | the variable a `*_env` key names is unset or empty |
| `scopes: at least one scope is required` | `scopes` is empty |
| `<where>.writes: must be 'approve' or 'off'` | any other value for `writes` |
| `<where>.code: must be 'off', 'on' or 'only'` | any other value for `code` |
| `approval: required when a scope has writes: approve` | a writable scope and no `approval` block |
| `approval: the approver id must be a Telegram user id (digits only)` | the approver variable holds a name, not the numeric id |
| `<where>: must be a list of regex strings` | `read` or `write` is not a list of strings |

Fix the key the message names, then start again. Every key is listed in [Configuration](reference.md#configuration).

## `401 unauthorized` from port 8000

Every path except `GET /healthz` needs `Authorization: Bearer <value of the ingress_token_env variable>`. A client that connects to switchboard directly with its own key gets `401 unauthorized`. In the intended set-up only the gateway holds that bearer, and it sends it through `backendAuth` ([Deploy](deploy.md#route-clients-through-the-gateway)). Point clients at the gateway route, not at switchboard.

## The client sees an empty catalog or `No matching tool`

At start switchboard asks the gateway for each scope's tool list and waits at most 20 seconds per scope (`STARTUP_WAIT_S` in [server.py](../../src/switchboard/server.py)). If the gateway is not up by then, switchboard starts anyway and the `search` description lists every configured server without tool counts. Calls then fail with `upstream <scope> unavailable` until the gateway answers.

Check that `upstream` and the scope's `upstream_route` form the URL the gateway serves, and that the variable named by `key_env` holds that route's key. Then restart switchboard.

`lab_search` with `{}` returns `No matching tool. Servers: ...` when the query matches nothing. Search by `server` or a word from the tool's name or description instead.

## `unknown tool '<name>'`

The name is not in this scope's catalog. When a close name exists, the message adds `did you mean: ...`. Tool names are `<server>_<tool>`, where `<server>` is the gateway target and the part before the first `_` ([How it works](how-it-works.md#the-catalog-and-search)). Use `search` to list the names.

## `<tool> is a write tool; use write(tool, args, reason)`

You called `read` on a tool that switchboard classes as a write. Either call `write`, or, if the tool only reads, add it to its server's `read` regexes or set `trust_annotations: true` ([how the checks apply](how-it-works.md#read-or-write)). A tool whose server has no `servers` entry, that sets `destructiveHint`, or that matches no `read` rule counts as a write.

## `this scope is read-only`

`write` was called on a scope with `writes: off`. Use a route whose scope has `writes: approve` and an `approval` block ([Allow writes](approvals.md#allow-writes)).

## `expired; nothing was executed`

Nobody tapped Approve before the timeout, so the tool did not run. The default is `approval.timeout_s: 50` seconds, and a scope can override it with `approval_timeout_s`. Two causes are common:

- the approver did not see the message in time, or the message went to a different account than `approver_id_env`: only that account's taps count, and any other tap gets "expired or unknown";
- the client gives up first. Give your client a tool timeout longer than the approval timeout ([What the agent gets back](approvals.md#what-the-agent-gets-back)).

Get the approval ready and call `write` again. Pending requests live in memory, so a restart also expires them.

## `approval unavailable (...)`

The write did not run, because switchboard could not ask. The text in brackets says why:

- `telegram <method>: <ExceptionName>` or a Telegram error description: the Bot API was unreachable or refused the call. Check the token variable and, if you set `SWITCHBOARD_TELEGRAM_API`, that URL.
- `the arguments are too large to show on the phone ...`: the approval message cannot show the arguments even with each value capped. Split the write into smaller ones.

## `denied; nothing was executed`

The approver tapped Deny. Nothing ran.

## `approved, but the result is unknown`

The approver tapped Approve and the call started, but the upstream failed or did not answer within 300 seconds. The write may or may not have happened. Check the target system before you retry. The audit log has a `running` line for the call and a closing line with `unknown` ([audit log](reference.md#audit-log)).

## `result is over 5000000 chars; narrow it with query`

The shaped result passed the ceiling. Pass `query`, a JMESPath expression, to keep only the part you need. A `query` needs a JSON result: on plain text it fails with `query needs a JSON result`, and an expression that does not compile fails with `bad query: ...`.

## `result expired; run the tool again`

The cached result you tried to page is gone. It expires after `results.cache_ttl_s` (600 seconds by default), it may have been evicted once `results.cache_max_bytes` filled, and it belongs to one scope. Run the tool again and read the pages sooner, or raise those two settings.

## `run` refuses a script

With `code: on` or `only`, a script is checked before it runs. The refusals ([codemode.py](../../src/switchboard/codemode.py)) are `syntax error: ... (line N)`, `imports are not available; use call, search, stubs, json`, `<NodeType> is not available`, `attribute .<name> is not available` and `name <name> is not available`. Rewrite the script with only `call`, `search`, `stubs` and `json`.

Two failures happen at run time: `the script ran past 300s and was stopped`, and `the script's process ended without a result (out of memory?)`. A script cannot call a write tool: `<name> is a write tool; writes are not available inside run`. Make the write a separate `write` call.

## `switchboard measure` prints nothing useful

`switchboard measure` exits with status 2 and one line on stderr in two cases. `No MCP client config found. Pass a file: switchboard measure path/to/.mcp.json` means it found no client config in the current directory or your home; pass the file as an argument. `cannot read <path>: <ExceptionName>` means the file is missing or is not JSON. A server entry it cannot use (for example `environment variable NAME is not set`, `stdio server without a command` or `disabled in the config`) is listed in the report with that error, and `--timeout` (default 60 seconds) bounds the wait for each server ([Measurement](measurement.md)).

## Report a problem

Open an issue at <https://github.com/Egoushka/switchboard/issues/new/choose>. Include:

- the switchboard version (`switchboard` in [pyproject.toml](../../pyproject.toml) or the image tag),
- your OS and how you run it (container or `uv run`), and which gateway and version,
- the config with secrets removed, the call you made and the exact error text,
- the relevant log lines.

Do not paste bearers, bot tokens or the arguments of a write.
