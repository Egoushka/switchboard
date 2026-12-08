# Changelog

Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). Versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [1.3.0] - 2026-12-08

### Added

- `switchboard doctor`: one paste-able report (version, platform, which settings are set, checks); redacts secrets, private addresses and home paths, sends nothing, exits 1 when a check fails. `switchboard --version`.

## [1.2.0] - 2026-12-02

### Added

- `switchboard measure [config]`: reads your MCP client config, connects to each server and prints what its tools cost an agent before the first call, against the same servers behind switchboard. `--json` for scripts; secrets in headers are never printed.

## [1.1.2] - 2026-12-02

### Fixed

- The upstream session no longer caps one SSE event at the SDK's 1 MiB: the homelab's tool catalog is larger, so every read and run failed with "upstream unavailable".

## [1.1.1] - 2026-12-02

### Fixed

- A failed upstream request or connect is logged with its cause; before, only "upstream unavailable" reached the caller.

## [1.1.0] - 2026-12-02

### Added

- `run(code)`, behind `scopes.<name>.code: on | only`: a Python script chains read tools in a child process and returns only its final value. Writes are refused inside it. Spec: `docs/specs/2026-12-01-code-mode.md` (issue #7).

## [1.0.0] - 2026-10-06

### Added

- `SWITCHBOARD_TELEGRAM_API`: the Bot API server to call, `https://api.telegram.org` by default.
- Tests for a write whose upstream call fails or times out after approval, `main()` and its environment variables, every Prometheus series, the MCP progress notification, and a gateway that is down or silent at start.
- The smoke test covers a scope with writes against a fake Telegram, and CI runs it on every push and pull request.
- `LICENSE` (MIT).

### Fixed

- Telegram approvals never completed: `BotAPI.updates` passed `timeout` twice to `_call`, so every `getUpdates` raised `TypeError` and no tap reached switchboard. Every write expired. Unit tests missed it because they replace the whole `BotAPI`.

## [0.1.0] - 2026-09-29

First tagged version: the `search`, `describe`, `read`, `write` and `more` tools per scope behind agentgateway, Telegram approval of writes with an audit line, result shaping and paging, Prometheus metrics, and a container image.
