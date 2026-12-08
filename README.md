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

An agent connected to every MCP server I run reads hundreds of tool definitions before it reads the task, and any
one of those tools can change something. I wanted the agent to look tools up instead of carrying them all, and I
wanted a person, not the tool's own description of itself, to decide what may write.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset=".github/readme/demo-dark.svg">
  <img alt="Terminal recording: switchboard measure: what 184 tools cost an agent, and what 5 cost" src=".github/readme/demo-light.svg">
</picture>

<sub>One real run of `switchboard measure` on the author's own MCP client config, kept in <a href=".github/readme/demo.txt">.github/readme/demo.txt</a> (the header lines are left out): 184 tools cost 53,908 tokens before the first call; through switchboard, 779. Tokens are characters / 4, the estimate described in <a href="docs/guide/measurement.md">measurement</a>.</sub>

## Quickstart

You need Python 3.13, [uv](https://docs.astral.sh/uv/) and git. This clones the repository, runs the offline unit
tests that need no gateway, and runs `switchboard measure` against a small stdio MCP server kept in the repo
(`tests/fake_mcp_stdio.py`). It needs no account, no Telegram bot and no Docker.

```sh
pip install uv
git clone --depth 1 https://github.com/Egoushka/switchboard && cd switchboard
uv sync --frozen
uv run switchboard --version
uv run pytest tests/test_catalog.py tests/test_config.py tests/test_shaping.py
uv run switchboard measure .github/readme/demo-mcp.json
```

The last command prints the cost of the two tools of that fake server and what the same two would cost behind
switchboard. With only two tools the five switchboard definitions cost more than they save (the report says so, with a
negative saving); the saving in the demo above comes from 184 tools.

### Run the server against your gateway

Needs an MCP gateway with a route per scope (switchboard was written for [agentgateway](https://agentgateway.dev)),
a bearer token the gateway sends, and, for `write`, a Telegram bot token and your Telegram user id. Nothing here runs
without them, so it is not part of the proven quickstart above.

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
  `write` runs it after approval, `more` pages a long result. A scope can add `run(code)`: a script chains read tools
  and only its final value reaches the agent: 82.9% fewer tokens on 10 recorded tasks
  ([how it was measured, and its limits](docs/guide/measurement.md)).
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

## What it does not do

- It does not hold client keys or allow-lists: the gateway owns them, and switchboard accepts the one bearer the
  gateway sends.
- It does not merge MCP servers: each scope reads one gateway route.
- It serves MCP over Streamable HTTP only, with no stdio mode.
- It has one approval channel, a Telegram bot, and one approver per process.
- It keeps nothing on disk and reads its config once, at start.

The [overview](docs/guide/index.md#what-it-does-not-do) has the full list.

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
