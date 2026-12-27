<picture>
  <source media="(prefers-color-scheme: dark)" srcset=".github/readme/banner-dark.svg">
  <img alt="switchboard: One MCP front door to every tool behind your gateway: agents see five tools instead of hundreds, and every write waits for a tap on your phone." src=".github/readme/banner-light.svg" width="100%">
</picture>

<p>
  <a href="https://github.com/Egoushka/switchboard/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/Egoushka/switchboard/actions/workflows/ci.yml/badge.svg"></a>
  <a href="LICENSE"><img alt="Licence: MIT" src="https://img.shields.io/badge/licence-MIT-5f5a51"></a>
</p>

One MCP front door to every tool behind your gateway: agents see five tools instead of hundreds, and every write waits for a tap on your phone.

<!-- readme:status:start -->
**Active**. I work on it this month.
<!-- readme:status:end -->

An agent connected to many MCP servers reads hundreds of tool definitions before it reads the task, and any one of
those tools can change something. With switchboard it looks tools up when it needs them, and your config and a person
decide what may write, not the tool's description of itself. (MCP, the Model Context Protocol, is how agents such as
Claude Code, Cursor or OpenCode call tools.)

`switchboard measure` runs on its own. The server sits behind [agentgateway](https://agentgateway.dev), and writes need
a Telegram bot.

## What you can do with it

- **Give an agent tools that change things and keep the last word.** A `write` call puts the tool, every argument and
  the agent's reason on your phone with Approve and Deny. Denied or unanswered means nothing ran.
  [Approve writes on your phone](docs/guide/approvals.md) sets it up.
- **See what your MCP servers cost before you install anything else.** One `switchboard measure` command reads the
  client config you already have (Claude Code, Claude Desktop, Cursor, OpenCode) and prints tokens per server and the
  heaviest tools. See the [quickstart](#quickstart).
- **Let the agent chain tools without reading every result.** With `code: on`, `run(code)` calls several read tools
  from one script and returns only the last value: 82.9% fewer tokens on 10 recorded tasks
  ([method and limits](docs/guide/measurement.md)).
- **Give each agent a different reach over the same tools.** A scope is its own endpoint: `writes: "off"` for an
  unattended job, `writes: approve` for the session you watch. The approval message names the client the gateway
  reports, so you know which agent is asking.
- **Answer "what did my agent change?"** Each approved write logs one JSON line before the call and one after, with a
  hash of the arguments. Prometheus metrics count calls, approvals, the wait for a tap, and result size before and
  after trimming.
- **Put ordinary MCP servers behind it, unchanged.** agentgateway starts stdio servers or connects to HTTP ones;
  switchboard searches all their tools at once. The example below does it with two public reference servers.

## A whole session on your own machine

No Telegram account and no Docker: the repo's fake Telegram taps the buttons (it denies anything containing
`deny-me`), and a short script plays the agent. You need uv, Node (`npx`) and an agentgateway binary; this is the
Linux x86_64 one, others are on its [release page](https://github.com/agentgateway/agentgateway/releases/tag/v1.5.0).

```sh
git clone --depth 1 https://github.com/Egoushka/switchboard && cd switchboard
python3 -c 'import urllib.request as u; u.urlretrieve("https://github.com/agentgateway/agentgateway/releases/download/v1.5.0/agentgateway-linux-amd64", "agentgateway")'
chmod +x agentgateway
sh examples/local/run.sh
```

[examples/local](examples/local/) holds the gateway config (a filesystem server over three notes, and a memory
server), the switchboard config, the [agent script](examples/local/agent.py) and the runner. It uses ports 3000, 8000,
8081 and 9109, some on all interfaces, so run it on a network you trust. The output, trimmed:

```text
tools the agent sees: search, describe, read, run, write, more

> search {"query": "read a text file", "limit": 3}
files_read_file [read] — Read the complete contents of a file as UTF-8 text.
files_read_media_file [read] — Read a file and return its bytes as a base64-encoded content block with a MIME type.
files_read_text_file [read] — Read the complete contents of a file from the file system as text.

> run ...
{"kitchen":["order the worktop"],"garden":["fix the gate","buy seeds"],"recipes":[]}

> write {"tool": "memory_create_entities", "args": {"entities": [{"name": "Fix the gate", ...}]}, "reason": "keep the open task"}
{"entities":[{"name":"Fix the gate","entityType":"task","observations":["from the notes"]}]}

> write {"tool": "memory_create_entities", "args": {"entities": [{"name": "deny-me", ...}]}, "reason": "the person says no"}
error: denied; nothing was executed

> read {"tool": "memory_read_graph", "query": "entities[].name"}
["Fix the gate"]
```

The `run` call read three files in one script; the agent got one line back. The approver's phone showed this for the
first write:

```text
Write request · work · work
memory_create_entities
keep the open task
{
 "entities": [
  {
   "name": "Fix the gate",
   "entityType": "task",
   "observations": [
    "from the notes"
   ]
  }
 ]
}
```

## Quickstart

You need Python 3.13 or newer, and git. The three servers measured here are Python ones. This prints what
they cost an agent. No account, no gateway.

```sh
pip install uv
cat > mcp.json <<'JSON'
{"mcpServers": {
  "git":   {"command": "uvx", "args": ["mcp-server-git"]},
  "time":  {"command": "uvx", "args": ["mcp-server-time"]},
  "fetch": {"command": "uvx", "args": ["mcp-server-fetch"]}
}}
JSON
uvx --from git+https://github.com/Egoushka/switchboard switchboard measure mcp.json
```

The end of the report:

```text
server  tools    tokens
git        15     1,852
time        3       504
fetch       1       318
total      19     2,675

Behind switchboard:
  5 tool definitions (search, describe, read, write, more) with your server list: 534 tokens
  a typical search result: 54 tokens
  before the first call: 588 tokens, against 2,675 now (saving 78%)
```

Now drop `mcp.json` from the command: it finds the client configs in the current directory and your home, and measures
your own setup. Add `--json` to get the numbers for a script. It starts every server the config lists, as your client
would.

The saving grows with the number of tools. With a handful of small ones it can be negative, and the report says so.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset=".github/readme/demo-dark.svg">
  <img alt="Terminal recording: switchboard measure: what 184 tools cost an agent, and what 5 cost" src=".github/readme/demo-light.svg">
</picture>

<sub>One real run of `switchboard measure` on the author's own MCP client config, kept in <a href=".github/readme/demo.txt">.github/readme/demo.txt</a> (the header lines are left out): 184 tools cost 53,908 tokens before the first call; through switchboard, 779. Tokens are characters / 4, the estimate described in <a href="docs/guide/measurement.md">measurement</a>.</sub>

## Run it against your gateway

Needs an MCP gateway with a route per scope (switchboard was written for [agentgateway](https://agentgateway.dev)),
a bearer token the gateway sends, and, for `write`, a Telegram bot token and your Telegram user id. Replace the
`change-me` values and the route with yours.

```text
cat > config.yaml <<'YAML'
upstream: http://127.0.0.1:3000
ingress_token_env: SWITCHBOARD_INGRESS_TOKEN
scopes:
  read: {upstream_route: /mcp/read, key_env: SWITCHBOARD_READ_KEY, writes: "off"}
YAML
export SWITCHBOARD_CONFIG=$PWD/config.yaml SWITCHBOARD_INGRESS_TOKEN=change-me SWITCHBOARD_READ_KEY=change-me
uv run switchboard doctor   # a report of version, platform, settings that are set, and what failed
uv run switchboard          # MCP on :8000, /healthz, metrics on :9109
```

The container image is `ghcr.io/egoushka/switchboard:<version>`, pushed by CI for each `v*` tag
([ci.yml](.github/workflows/ci.yml)). [Deploy](docs/guide/deploy.md) covers the config, the environment and routing
clients; [Quickstart guide](docs/guide/quickstart.md) runs the full smoke stack in Docker.

> [!WARNING]
> `pip install switchboard` installs an unrelated PyPI project. Use the container image or a clone.

## What it does

- **Five tools instead of hundreds.** `search` finds a tool, `describe` returns its arguments, `read` runs it,
  `write` runs it after approval, `more` pages a long result. A scope can add `run(code)`, a script that chains
  read tools.
- **Config decides what reads.** A tool is `read` only if the config says so. A server with no entry is all
  `write`, and a `destructiveHint` always forces `write`.
- **Approvals you can trust.** Each write shows every argument on Telegram, with zero-width and bidi characters
  printed as visible escapes. Approvals are single-use, bound to exactly the arguments shown, denied on timeout
  and refused when Telegram is unreachable.
- **Small results.** Nulls dropped, an optional JMESPath `query` applied, the first page capped at 6,000 characters.
- **An audit line per write**, before and after the call, with a hash of the arguments, never the arguments.
- **A measuring command.** `switchboard measure [config.json]` reads your MCP client config (Claude Code, Claude
  Desktop, Cursor, OpenCode or a plain `mcpServers` file), connects to every server and prints what its tools cost an
  agent. A server it cannot reach is listed with its reason; header values and secrets never print.

## How it works

```mermaid
flowchart LR
  agent[AI agent] -- "search · describe · read · write · more" --> sb[switchboard]
  sb -- one session per scope --> gw[agentgateway]
  gw --> s1[GitHub MCP]
  gw --> s2[Telegram MCP]
  gw --> s3[... every other MCP server]
  sb -- "write? show every argument" --> tg[Telegram bot]
  tg -- Approve / Deny --> sb
```

Each *scope* in the config is an MCP endpoint at `/mcp/<scope>` holding one long-lived session to a gateway route.
`search` ranks that route's tools with BM25 over server name, description and tool name. `write` sends the tool,
its arguments and the agent's reason to Telegram and runs the call once if Approve arrives before the timeout
(50 s by default). An approved call runs to the end even if the client gives up.
[How it works](docs/guide/how-it-works.md) follows one request through every part.

## Docs

- [Overview](docs/guide/index.md): who it is for, the tools, limits, status
- [Quickstart](docs/guide/quickstart.md): the smoke stack, step by step
- [Deploy](docs/guide/deploy.md): config, environment, container, routing clients, measuring the savings
- [Approvals](docs/guide/approvals.md): what the approver sees, what the agent gets back, the audit log
- [How it works](docs/guide/how-it-works.md) · [Reference](docs/guide/reference.md) · [Status and evidence](docs/guide/status.md) · [Troubleshooting](docs/guide/troubleshooting.md)
- [Changelog](CHANGELOG.md)

## What it does not do

- It does not hold client keys or allow-lists: the gateway owns them, and switchboard accepts the one bearer the
  gateway sends.
- It does not merge MCP servers: each scope reads one gateway route.
- It serves MCP over Streamable HTTP only, with no stdio mode.
- It has one approval channel, a Telegram bot, and one approver per process.
- It keeps nothing on disk and reads its config once, at start.
- Its server instructions and some messages are fixed text written for the author's own setup (they name the author
  and a homelab), with no config key to change them.
- The `run(code)` script limits are a second line of defence, not a sandbox boundary: a script that broke out of Python
  could use the process's network ([design note](docs/specs/2026-12-01-code-mode.md#safety)).

The [overview](docs/guide/index.md#what-it-does-not-do) has the full list.

## Where it is going

| | What | Source |
|---|---|---|
| Works today | `code: only` scopes, where the agent gets `run` in place of `search`, `describe` and `read` | [reference](docs/guide/reference.md#tools) |
| Works today | Your own Telegram Bot API server, through `SWITCHBOARD_TELEGRAM_API` | [`__main__.py`](src/switchboard/__main__.py) |
| Idea | Another approval channel or a second approver; the approver already takes its bot client as an argument | [status](docs/guide/status.md), [approval.py](src/switchboard/approval.py) |
| Idea | Your own server instructions, so the agent reads about your tools and not the author's | [status](docs/guide/status.md), [server.py](src/switchboard/server.py) |
| Idea | stdio transport, config reload without a restart, approvals that survive one | [status](docs/guide/status.md) |

## Help and feedback

- **Something broke or surprised you:** [open an issue](https://github.com/Egoushka/switchboard/issues/new/choose). The
  bug form asks for the output of `switchboard doctor`, which lists the version, platform and which settings are set
  (never their values) and sends nothing anywhere.
- **A question or an idea:** [start a discussion](https://github.com/Egoushka/switchboard/discussions).
- **A security problem:** follow the [security policy](https://github.com/Egoushka/switchboard/security/policy), not a public issue.

## Licence

[MIT](LICENSE).

<!-- readme:footer:start -->
---

<sub>Made by [Yehor Hrabovskyi](https://hrabovskyi.online) · [MIT licence](LICENSE).</sub>
<!-- readme:footer:end -->
