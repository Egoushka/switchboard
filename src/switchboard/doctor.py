"""`switchboard doctor`: one paste-able markdown report for a bug report. Prints names, never values; sends nothing."""

from __future__ import annotations

import ipaddress
import os
import platform
import re
import subprocess
import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from urllib.parse import urlsplit

import yaml

from switchboard import __version__
from switchboard.config import ConfigError, load

DEFAULT_CONFIG = "/config/config.yaml"
SETTINGS = ("SWITCHBOARD_CONFIG", "SWITCHBOARD_PORT", "SWITCHBOARD_METRICS_PORT", "SWITCHBOARD_TELEGRAM_API")
PRIVATE_SUFFIXES = (".lab", ".ts.net", ".local", ".lan", ".internal", ".home.arpa", ".corp", ".intranet")

_URL = re.compile(r"(?P<scheme>[a-zA-Z][a-zA-Z0-9+.-]*)://(?P<auth>[^/\s@]*@)?(?P<host>\[[0-9a-fA-F:]+\]|[^/\s:?#]+)")
_IPV4 = re.compile(r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w.])")
_HOST = re.compile(
    r"(?<![\w.-])(?:[a-zA-Z0-9-]+\.)*(?:lab|local|lan|internal|corp|intranet|ts\.net|home\.arpa)(?![\w-])",
    re.IGNORECASE,
)
_ENV_NAME = re.compile(r"[A-Z][A-Z_]+")  # SWITCHBOARD_METRICS_PORT is long but is a name, not a secret
_TOKENS = (
    re.compile(r"\b\d{6,}:[A-Za-z0-9_-]{20,}"),  # Telegram bot token
    re.compile(r"(?i)\bbearer\s+\S+"),
    re.compile(r"\b(?:sk|pk|ghp|gho|ghs|ghu|github_pat|glpat|xox[a-z]|AKIA|AIza)[-_A-Za-z0-9]{8,}"),
    re.compile(r"\b[A-Fa-f0-9]{32,}\b"),
    re.compile(r"\b[A-Za-z0-9_-]{24,}\b"),  # any long opaque run
)


def _private(host: str) -> bool:
    host = host.strip("[]").lower().rstrip(".")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return "." not in host and host != "localhost" or host.endswith(PRIVATE_SUFFIXES)
    return (ip.is_private or ip.is_link_local or ip in ipaddress.ip_network("100.64.0.0/10")) and not ip.is_loopback


def redact(text: str, home: str | None = None) -> str:
    """Home path to ~, credentials in URLs, token-shaped strings, private addresses and non-public host names."""
    home = home if home is not None else str(Path.home())
    if len(home) > 1:
        text = text.replace(home, "~")

    def url(m: re.Match[str]) -> str:
        host = "<private-host>" if _private(m["host"]) else m["host"]
        return f"{m['scheme']}://{'<credentials>@' if m['auth'] else ''}{host}"

    text = _URL.sub(url, text)
    text = _IPV4.sub(lambda m: "<private-address>" if _safe_private(m[0]) else m[0], text)
    text = _HOST.sub("<private-host>", text)
    for pattern in _TOKENS:
        text = pattern.sub(lambda m: m[0] if _ENV_NAME.fullmatch(m[0]) else "<redacted>", text)
    return text


def _safe_private(value: str) -> bool:
    try:
        return _private(value)
    except ValueError:
        return False


def commit(env: Mapping[str, str]) -> str:
    """The build's commit: SWITCHBOARD_COMMIT (an image build sets it), else the checkout's HEAD, else unknown."""
    if env.get("SWITCHBOARD_COMMIT"):
        return env["SWITCHBOARD_COMMIT"]
    try:
        out = subprocess.run(
            ["git", "-C", str(Path(__file__).parent), "rev-parse", "--short=12", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
        )
        return out.stdout.strip() or "unknown"
    except (OSError, subprocess.CalledProcessError):
        return "unknown (installed package)"


def _env_names(raw: object) -> list[str]:
    """Names of every env var the config points at (*_env keys), so the report can say which are set."""
    names: list[str] = []
    if isinstance(raw, Mapping):
        for key, value in raw.items():
            if isinstance(key, str) and key.endswith("_env") and isinstance(value, str):
                names.append(value)
            else:
                names += _env_names(value)
    return sorted(set(names))


def _port(env: Mapping[str, str], name: str, default: int) -> int:
    value = int(env.get(name, default))
    if not 0 < value < 65536:
        raise ValueError("out of range 1-65535")
    return value


def _checks(env: Mapping[str, str], raw: object, raw_error: str | None) -> list[tuple[str, bool, str]]:
    checks: list[tuple[str, bool, str]] = []
    major_minor = sys.version_info[:2]
    checks.append(("python", major_minor >= (3, 13), f"Python {major_minor[0]}.{major_minor[1]}, needs 3.13 or newer"))

    path = env.get("SWITCHBOARD_CONFIG", DEFAULT_CONFIG)
    if raw_error:
        checks.append(("config file", False, raw_error))
    else:
        checks.append(("config file", True, "readable, valid YAML"))
        try:
            cfg = load(path, env)
            checks.append(("config", True, f"{len(cfg.scopes)} scope(s), {len(cfg.servers)} described server(s)"))
            parts = urlsplit(cfg.upstream)
            ok = parts.scheme in ("http", "https") and bool(parts.hostname)
            checks.append(
                ("upstream url", ok, "http(s) URL with a host" if ok else "must be an http(s) URL with a host")
            )
        except ConfigError as e:
            checks.append(("config", False, str(e)))
        except OSError as e:
            checks.append(("config", False, f"cannot read: {e.strerror}"))

    try:
        port, metrics = _port(env, "SWITCHBOARD_PORT", 8000), _port(env, "SWITCHBOARD_METRICS_PORT", 9109)
        checks.append(
            (
                "ports",
                port != metrics,
                f"MCP on {port}, metrics on {metrics}"
                if port != metrics
                else "SWITCHBOARD_PORT and SWITCHBOARD_METRICS_PORT are equal",
            )
        )
    except ValueError as e:
        checks.append(("ports", False, f"not a valid port number ({e})"))
    return checks


def report(env: Mapping[str, str]) -> tuple[str, bool]:
    path = env.get("SWITCHBOARD_CONFIG", DEFAULT_CONFIG)
    raw: object = None
    raw_error = None
    try:
        with open(path) as f:
            raw = yaml.safe_load(f)
    except OSError as e:
        raw_error = f"cannot read {path}: {e.strerror}"
    except yaml.YAMLError:
        raw_error = f"{path} is not valid YAML"

    checks = _checks(env, raw, raw_error)
    lines = [
        "## switchboard doctor",
        "",
        "### Tool",
        f"- name: switchboard\n- version: {__version__}\n- commit: {commit(env)}",
        "",
        "### Platform",
        f"- os: {platform.system()} {platform.release()}",
        f"- arch: {platform.machine()}",
        f"- runtime: {platform.python_implementation()} {platform.python_version()}",
        "",
        "### Configuration",
    ]
    lines += [f"- {name}: {'set' if env.get(name) else 'not set'}" for name in SETTINGS]
    lines += [f"- {name}: {'set' if env.get(name) else 'not set'}" for name in _env_names(raw)]
    lines += ["", "### Checks"]
    lines += [f"- {'ok' if ok else 'fail'}: {name}: {detail}" for name, ok, detail in checks]
    return redact("\n".join(lines) + "\n"), all(ok for _, ok, _ in checks)


def main(argv: list[str], env: Mapping[str, str] = os.environ, out: Callable[[str], object] = sys.stdout.write) -> int:
    if argv:
        out("usage: switchboard doctor\n")
        return 2
    text, ok = report(env)
    out(text)
    return 0 if ok else 1
