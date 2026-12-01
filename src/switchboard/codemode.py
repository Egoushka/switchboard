"""run(code): a script chains read-tool calls in a child process and only its final value comes back."""

from __future__ import annotations

import ast
import json
import sys
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import anyio
from anyio.streams.buffered import BufferedByteReceiveStream

# The wall-clock bound for one run: the same ceiling an approved write gets.
RUN_TIMEOUT_S = 300  # derive: the same ceiling as WRITE_TIMEOUT_S in server.py
BANNED_ATTRS = frozenset({"format", "format_map", "mro"})
BANNED_PREFIXES = ("_", "gi_", "ag_", "cr_", "f_", "tb_")
BUILTINS = ["abs", "all", "any", "bool", "dict", "enumerate", "filter", "float", "int", "isinstance", "len", "list", "map", "max", "min", "print", "range", "reversed", "round", "set", "sorted", "str", "sum", "tuple", "zip", "None", "True", "False", "Exception", "ValueError", "KeyError", "TypeError", "IndexError"]


class CodeRefused(Exception):
    pass


def check(code: str) -> None:
    """Refuse code that could reach outside the script's own values."""
    try:
        tree = ast.parse(code, "<run>")
    except SyntaxError as e:
        raise CodeRefused(f"syntax error: {e.msg} (line {e.lineno})") from None
    for node in ast.walk(tree):
        if isinstance(node, ast.Import | ast.ImportFrom):
            raise CodeRefused("imports are not available; use call, search, stubs, json")
        if isinstance(node, ast.ClassDef | ast.AsyncFunctionDef | ast.Await | ast.Global | ast.Nonlocal):
            raise CodeRefused(f"{type(node).__name__} is not available")
        if isinstance(node, ast.Attribute) and (node.attr in BANNED_ATTRS or node.attr.startswith(BANNED_PREFIXES)):
            raise CodeRefused(f"attribute .{node.attr} is not available")
        if isinstance(node, ast.Name) and node.id.startswith("_"):
            raise CodeRefused(f"name {node.id} is not available")


def memory_limit_bytes() -> int | None:
    """A quarter of what the container may use: its cgroup limit, else the RAM that is free."""
    for path in ("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory/memory.limit_in_bytes"):
        try:
            raw = Path(path).read_text().strip()
        except OSError:
            continue
        if raw.isdigit() and int(raw) < 1 << 50:
            return int(raw) // 4
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) * 1024 // 4
    except OSError:
        pass
    return None


# The child. Protocol on the original stdout/stdin: one JSON object per line. The user's code gets neither.
CHILD = r'''
import io, json, os, resource, sys
proto_out = os.fdopen(os.dup(1), "w", buffering=1)
proto_in = os.fdopen(os.dup(0), "r")
sys.stdout = captured = io.StringIO()
sys.stdin = io.StringIO()
limit = int(os.environ.get("SB_MEM", "0"))
if limit:
    resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
spec = json.loads(proto_in.readline())

def rpc(op, **kw):
    proto_out.write(json.dumps({"op": op, **kw}) + "\n")
    msg = json.loads(proto_in.readline())
    if "error" in msg:
        raise Exception(msg["error"])
    return msg["value"]

def call(tool, **args):
    return rpc("call", tool=tool, args=args)

def search(query="", server=""):
    return rpc("search", query=query, server=server)

def stubs(*tools):
    return rpc("stubs", tools=list(tools))

class Json:
    loads = staticmethod(json.loads)
    dumps = staticmethod(json.dumps)

import builtins
safe = {n: getattr(builtins, n) for n in spec["builtins"]}
env = {"__builtins__": safe, "call": call, "search": search, "stubs": stubs, "json": Json}
out = {}
try:
    exec(compile(spec["code"], "<run>", "exec"), env)
    if "result" in env:
        out["value"] = env["result"]
    else:
        out["printed"] = captured.getvalue()
    json.dumps(out)
except BaseException as e:
    out = {"error": f"{type(e).__name__}: {e}"}
proto_out.write(json.dumps({"op": "done", **out}, default=str) + "\n")
'''


async def run(
    code: str,
    call: Callable[[str, dict[str, Any]], Awaitable[Any]],
    search: Callable[[str, str], Awaitable[Any]],
    stubs: Callable[[list[str]], Awaitable[str]],
    timeout_s: float | None = None,
) -> dict[str, Any]:
    """Run a script; its own calls are served here, in this process, by the callbacks. Returns {value|printed|error}."""
    check(code)
    timeout_s = timeout_s or RUN_TIMEOUT_S
    env = {"PATH": "/usr/bin:/bin", "SB_MEM": str(memory_limit_bytes() or 0)}
    spec = json.dumps({"code": code, "builtins": BUILTINS}) + "\n"
    with anyio.move_on_after(timeout_s) as scope:
        async with await anyio.open_process([sys.executable, "-I", "-c", CHILD], env=env, cwd="/tmp") as proc:
            assert proc.stdin is not None and proc.stdout is not None
            lines = BufferedByteReceiveStream(proc.stdout)
            try:
                await proc.stdin.send(spec.encode())
                while True:
                    try:
                        raw = await lines.receive_until(b"\n", 64_000_000)
                    except (anyio.EndOfStream, anyio.IncompleteRead):
                        return {"error": "the script's process ended without a result (out of memory?)"}
                    msg = json.loads(raw)
                    if msg["op"] == "done":
                        msg.pop("op")
                        return msg
                    reply = await serve(msg, call, search, stubs)
                    await proc.stdin.send((json.dumps(reply, default=str) + "\n").encode())
            finally:
                proc.kill()
    if scope.cancelled_caught:
        return {"error": f"the script ran past {timeout_s:g}s and was stopped"}
    return {"error": "no result"}


async def serve(msg: dict[str, Any], call: Any, search: Any, stubs: Any) -> dict[str, Any]:
    try:
        if msg["op"] == "call":
            return {"value": await call(msg["tool"], msg["args"])}
        if msg["op"] == "search":
            return {"value": await search(msg["query"], msg["server"])}
        if msg["op"] == "stubs":
            return {"value": await stubs(msg["tools"])}
        return {"error": f"unknown op {msg['op']!r}"}
    except Exception as e:  # noqa: BLE001  the script sees the message and may catch it; nothing else leaks
        return {"error": str(e)}


JSON_TYPES = {"string": "str", "integer": "int", "number": "float", "boolean": "bool", "array": "list", "object": "dict"}


def stub(name: str, description: str, schema: dict[str, Any]) -> str:
    """A Python signature for a tool: required arguments first, then optional ones with a None default."""
    props = schema.get("properties") or {}
    required = [p for p in props if p in (schema.get("required") or [])]
    optional = [p for p in props if p not in required]

    def hint(p: str) -> str:
        t = props[p].get("type")
        return JSON_TYPES.get(t, "Any") if isinstance(t, str) else "Any"

    params = [f"{p}: {hint(p)}" for p in required] + [f"{p}: {hint(p)} = None" for p in optional]
    first = (description or "").strip().split("\n")[0][:140]
    return f"def {name}({', '.join(params)}) -> Any:  # {first}" if params else f"def {name}() -> Any:  # {first}"
