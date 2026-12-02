"""`switchboard measure`: what the tools in your MCP client config cost an agent before it does anything.

Reads a standard MCP client config (Claude Code, Claude Desktop, Cursor, OpenCode, plain mcpServers), connects to every
server it lists, and counts the tokens its tool definitions take, against the same tools behind switchboard's tools.
Tokens are characters / 4 of name + description + compact input schema JSON, the estimate docs/guide/measurement.md uses.
A secret (header value, token in an env var, URL credential) is scrubbed from every line this prints.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import subprocess
import sys
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlsplit

import anyio
import mcp_types as types
from mcp.client import Client
from mcp.client.sse import sse_client
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.client.streamable_http import streamable_http_client
from mcp.server.mcpserver import MCPServer
from mcp.shared._httpx_utils import create_mcp_http_client

from switchboard.catalog import Index, build, render_catalog
from switchboard.config import Approval, Config, Results, Scope
from switchboard.server import ScopeTools, register

SECRET_KEY = re.compile(r"token|key|secret|passw|auth|credential|bearer|cookie|session", re.IGNORECASE)
ENV_REF = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}|\$([A-Za-z_][A-Za-z0-9_]*)")


class ConfigProblem(Exception):
    pass


@dataclass
class ServerSpec:
    name: str
    kind: str  # stdio | http | sse
    command: str = ""
    args: list[str] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)
    url: str = ""
    headers: dict[str, str] = field(default_factory=dict)
    headers_helper: str = ""
    source: str = ""

    def secrets(self) -> set[str]:
        """Every value that must never reach the output."""
        found = set(self.headers.values())
        for value in list(self.headers.values()):  # "Bearer abc": the token alone leaks as easily as the whole
            if " " in value:
                found.add(value.split(" ", 1)[1])
        found |= {v for k, v in self.env.items() if SECRET_KEY.search(k)}
        if self.url:
            parts = urlsplit(self.url)
            found |= {v for _, v in parse_qsl(parts.query)}
            found |= {p for p in (parts.username, parts.password) if p}
        return {s for s in found if s}


@dataclass
class Measured:
    name: str
    tools: list[types.Tool] = field(default_factory=list)
    error: str = ""


def tool_chars(tool: types.Tool) -> int:
    schema = json.dumps(tool.input_schema or {}, separators=(",", ":"), ensure_ascii=False)
    return len(tool.name) + len(tool.description or "") + len(schema)


def tokens(chars: float) -> int:
    return round(chars / 4)


# --- reading configs ---------------------------------------------------------------------------------------------


def default_paths(cwd: Path, home: Path) -> list[Path]:
    candidates = [
        cwd / ".mcp.json",
        home / ".claude.json",
        home / ".claude" / ".claude.json",
        cwd / ".cursor" / "mcp.json",
        home / ".cursor" / "mcp.json",
        home / ".config" / "Claude" / "claude_desktop_config.json",
        home / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json",
        cwd / "opencode.json",
        home / ".config" / "opencode" / "opencode.json",
    ]
    return [p for p in candidates if p.is_file()]


def _entries(doc: Any) -> dict[str, Any]:
    """Every server entry in a config document, wherever its client keeps them."""
    if not isinstance(doc, dict):
        return {}
    found: dict[str, Any] = {}
    for key in ("mcpServers", "servers", "mcp"):
        if isinstance(doc.get(key), dict):
            found.update({n: v for n, v in doc[key].items() if isinstance(v, dict)})
    for project in (doc.get("projects") or {}).values():  # ~/.claude.json keeps per-project servers
        if isinstance(project, dict):
            for n, v in _entries(project).items():
                found.setdefault(n, v)
    return found


def _expand(text: str, env: dict[str, str]) -> str:
    def sub(m: re.Match[str]) -> str:
        name = m.group(1) or m.group(3)
        if name in env:
            return env[name]
        if m.group(2) is not None:
            return m.group(2)
        raise ConfigProblem(f"environment variable {name} is not set")

    return ENV_REF.sub(sub, text)


def parse_server(name: str, raw: dict[str, Any], env: dict[str, str], source: str = "") -> ServerSpec:
    if raw.get("disabled") is True or raw.get("enabled") is False:
        raise ConfigProblem("disabled in the config")
    kind = str(raw.get("type") or "").lower()
    command = raw.get("command")
    args = list(raw.get("args") or [])
    if isinstance(command, list):  # OpenCode: command is the whole argv
        command, args = (command[0] if command else ""), [*command[1:], *args]
    url = raw.get("url") or raw.get("serverUrl") or ""
    if kind in ("local", "stdio") or (not kind and command):
        kind = "stdio"
    elif kind == "sse":
        kind = "sse"
    elif kind in ("http", "remote", "streamable-http", "streamablehttp") or url:
        kind = "http"
    else:
        raise ConfigProblem("no command or url")
    spec = ServerSpec(name=name, kind=kind, source=source)
    # The secrets are known before expansion fails, so keep what was read even when a variable is missing.
    spec.env = {k: str(v) for k, v in {**(raw.get("env") or {}), **(raw.get("environment") or {})}.items()}
    spec.headers = {k: str(v) for k, v in (raw.get("headers") or raw.get("http_headers") or {}).items()}
    spec.headers_helper = str(raw.get("headersHelper") or "")
    if kind == "stdio":
        if not command:
            raise ConfigProblem("stdio server without a command")
        spec.command = _expand(str(command), env)
        spec.args = [_expand(str(a), env) for a in args]
    else:
        if not url:
            raise ConfigProblem("http server without a url")
        spec.url = _expand(str(url), env)
    spec.env = {k: _expand(v, env) for k, v in spec.env.items()}
    spec.headers = {k: _expand(v, env) for k, v in spec.headers.items()}
    return spec


def load_specs(paths: list[Path], env: dict[str, str]) -> tuple[list[ServerSpec], list[Measured]]:
    """Specs for every enabled server, and a failed Measured for each entry that cannot be used."""
    specs: list[ServerSpec] = []
    bad: list[Measured] = []
    seen: set[str] = set()
    for path in paths:
        try:
            doc = json.loads(path.read_text())
        except (OSError, ValueError) as e:
            raise ConfigProblem(f"cannot read {path}: {type(e).__name__}") from None
        for name, raw in _entries(doc).items():
            if name in seen:
                continue
            seen.add(name)
            try:
                specs.append(parse_server(name, raw, env, str(path)))
            except ConfigProblem as e:
                bad.append(Measured(name, error=str(e)))
    return specs, bad


# --- connecting ----------------------------------------------------------------------------------------------------


def scrub(text: str, secrets: set[str]) -> str:
    for secret in sorted(secrets, key=len, reverse=True):
        text = text.replace(secret, "***")
    return text


def flatten(exc: BaseException) -> list[BaseException]:
    if isinstance(exc, BaseExceptionGroup):
        return [leaf for sub in exc.exceptions for leaf in flatten(sub)]
    return [exc]


def reason(exc: BaseException, secrets: set[str]) -> str:
    leaf = flatten(exc)[0]
    text = " ".join(str(leaf).split())
    out = f"{type(leaf).__name__}: {text}" if text else type(leaf).__name__
    return scrub(out, secrets)[:300].rstrip()


def helper_headers(command: str) -> dict[str, str]:
    done = subprocess.run(command, shell=True, capture_output=True, text=True, timeout=30, check=False)
    if done.returncode != 0:
        raise ConfigProblem(f"headersHelper exited {done.returncode}")
    try:
        data = json.loads(done.stdout)
    except ValueError:
        raise ConfigProblem("headersHelper did not print a JSON object") from None
    if not isinstance(data, dict):
        raise ConfigProblem("headersHelper did not print a JSON object")
    return {str(k): str(v) for k, v in data.items()}


def transport(spec: ServerSpec, headers: dict[str, str], errlog: Any) -> AbstractAsyncContextManager[Any]:
    if spec.kind == "stdio":
        params = StdioServerParameters(command=spec.command, args=spec.args, env=spec.env or None)
        return stdio_client(params, errlog=errlog)
    if spec.kind == "sse":
        return sse_client(spec.url, headers=headers)

    @asynccontextmanager
    async def http():
        async with (
            create_mcp_http_client(headers=headers) as client,
            streamable_http_client(spec.url, http_client=client, max_sse_event_size=None) as streams,
        ):
            yield streams

    return http()


def devnull() -> Any:
    return open(os.devnull, "w")


async def list_all(spec: ServerSpec) -> list[types.Tool]:
    headers = dict(spec.headers)
    if spec.headers_helper:
        headers.update(await anyio.to_thread.run_sync(helper_headers, spec.headers_helper))
    with devnull() as errlog:  # a server's own stderr can echo its environment
        async with Client(transport(spec, headers, errlog)) as client:
            tools: list[types.Tool] = []
            cursor = None
            while True:
                page = await client.list_tools(cursor=cursor)
                tools += page.tools
                if not (cursor := page.next_cursor):
                    return tools


async def measure_one(spec: ServerSpec, timeout: float | None, out: dict[str, Measured]) -> None:
    secrets = spec.secrets()
    try:
        with anyio.fail_after(timeout):
            out[spec.name] = Measured(spec.name, tools=await list_all(spec))
    except TimeoutError:
        out[spec.name] = Measured(spec.name, error=f"no answer within {timeout:g}s")
    except ConfigProblem as e:
        out[spec.name] = Measured(spec.name, error=scrub(str(e), secrets))
    except Exception as e:  # noqa: BLE001  # one server failing never fails the run
        out[spec.name] = Measured(spec.name, error=reason(e, secrets))


async def measure_all(specs: list[ServerSpec], timeout: float | None) -> list[Measured]:
    done: dict[str, Measured] = {}
    async with anyio.create_task_group() as tg:
        for spec in specs:
            tg.start_soon(measure_one, spec, timeout, done)
    return [done[s.name] for s in specs]


# --- the switchboard side ------------------------------------------------------------------------------------------


async def switchboard_tools(counts: dict[str, int]) -> list[types.Tool]:
    """The tools switchboard really exposes (a read/write scope, code mode off), with a catalog of these servers."""
    scope = Scope("measure", "/", "", True, 1.0)
    cfg = Config(
        upstream="",
        ingress_token="",
        approval=Approval("", 0, 1.0),
        results=Results(),
        scopes={"measure": scope},
        servers={},
    )
    server = MCPServer("switchboard-measure")
    register(server, ScopeTools(cfg, scope, None, None, None, object()), render_catalog(counts, {}))  # type: ignore[arg-type]
    return [
        types.Tool(name=t.name, description=t.description, input_schema=t.input_schema)
        for t in await server.list_tools()
    ]


def typical_search_chars(tools: list[types.Tool]) -> float:
    """Mean size of a search result: each tool's own bare name as the query, switchboard's default of 8 hits."""
    infos = build(tools, {})
    if not infos:
        return 0.0
    index = Index(infos, {})
    sizes = []
    for info in infos:
        bare = info.name.partition("_")[2] or info.name
        hits = index.search(bare)
        sizes.append(len("\n".join(f"{t.name} [{t.verb}] — {t.summary}" for t in hits)))
    return sum(sizes) / len(sizes)


@dataclass
class Report:
    servers: list[dict[str, Any]]
    total_tools: int
    total_tokens: int
    heaviest: list[dict[str, Any]]
    switchboard: dict[str, Any]
    saving_percent: float | None


async def build_report(results: list[Measured]) -> Report:
    ok = [r for r in results if not r.error]
    servers = [
        {
            "server": r.name,
            "tools": len(r.tools),
            "tokens": tokens(sum(tool_chars(t) for t in r.tools)),
            "error": r.error or None,
        }
        for r in results
    ]
    all_tools = [(r.name, t) for r in ok for t in r.tools]
    total_chars = sum(tool_chars(t) for _, t in all_tools)
    heaviest = sorted(all_tools, key=lambda p: tool_chars(p[1]), reverse=True)[:5]
    meta = await switchboard_tools({r.name: len(r.tools) for r in ok})
    meta_tokens = tokens(sum(tool_chars(t) for t in meta))
    search_tokens = tokens(typical_search_chars([t for _, t in all_tools]))
    sb_total = meta_tokens + search_tokens
    total_tokens = tokens(total_chars)
    return Report(
        servers=servers,
        total_tools=len(all_tools),
        total_tokens=total_tokens,
        heaviest=[{"tool": t.name, "server": s, "tokens": tokens(tool_chars(t))} for s, t in heaviest],
        switchboard={
            "meta_tools": len(meta),
            "meta_tool_tokens": meta_tokens,
            "typical_search_tokens": search_tokens,
            "tokens": sb_total,
        },
        saving_percent=round(100 * (1 - sb_total / total_tokens), 1) if total_tokens else None,
    )


def render(report: Report, sources: list[str]) -> str:
    lines = ["switchboard measure: what your MCP tools cost an agent before it does anything", ""]
    lines.append("Config: " + (", ".join(sources) if sources else "none"))
    lines.append(
        "Tokens are an estimate: characters / 4 of name + description + input schema (docs/guide/measurement.md)."
    )
    lines.append("")
    width = max([len(s["server"]) for s in report.servers] + [6])
    lines.append(f"{'server':<{width}}  {'tools':>5}  {'tokens':>8}")
    for s in report.servers:
        if s["error"]:
            lines.append(f"{s['server']:<{width}}  unreachable: {s['error']}")
        else:
            lines.append(f"{s['server']:<{width}}  {s['tools']:>5}  {s['tokens']:>8,}")
    lines.append(f"{'total':<{width}}  {report.total_tools:>5}  {report.total_tokens:>8,}")
    if report.heaviest:
        lines += ["", "Heaviest tools:"]
        lines += [f"  {h['tokens']:>7,}  {h['tool']} ({h['server']})" for h in report.heaviest]
    sb = report.switchboard
    if not report.total_tools:
        return "\n".join(lines)
    lines += [
        "",
        "Behind switchboard:",
        f"  {sb['meta_tools']} tool definitions (search, describe, read, write, more) with your server list: {sb['meta_tool_tokens']:,} tokens",
        f"  a typical search result: {sb['typical_search_tokens']:,} tokens",
        f"  before the first call: {sb['tokens']:,} tokens, against {report.total_tokens:,} now"
        + (f" (saving {report.saving_percent:g}%)" if report.saving_percent is not None else ""),
    ]
    return "\n".join(lines)


# --- entry ---------------------------------------------------------------------------------------------------------


def to_json(report: Report) -> str:
    return json.dumps(report.__dict__, indent=2, ensure_ascii=False)


def main(
    argv: list[str] | None = None,
    env: dict[str, str] | None = None,
    cwd: Path | None = None,
    home: Path | None = None,
    stdout: Any = None,
) -> int:
    logging.getLogger("mcp").setLevel(logging.CRITICAL)  # a server that dies at start would print a traceback
    parser = argparse.ArgumentParser(prog="switchboard measure", description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "config", nargs="*", type=Path, help="MCP client config files (default: the ones found here and in ~)"
    )
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    parser.add_argument("--timeout", type=float, default=60.0, help="seconds to wait for one server (default 60)")
    args = parser.parse_args(argv)
    env = dict(os.environ) if env is None else env
    stdout = stdout or sys.stdout
    paths = args.config or default_paths(cwd or Path.cwd(), home or Path.home())
    if not paths:
        print("No MCP client config found. Pass a file: switchboard measure path/to/.mcp.json", file=sys.stderr)
        return 2
    try:
        specs, bad = load_specs(paths, env)
    except ConfigProblem as e:
        print(str(e), file=sys.stderr)
        return 2

    async def run() -> Report:
        results = await measure_all(specs, args.timeout)
        return await build_report([*results, *bad])

    report = anyio.run(run)
    print(to_json(report) if args.json else render(report, [str(p) for p in paths]), file=stdout)
    return 0
