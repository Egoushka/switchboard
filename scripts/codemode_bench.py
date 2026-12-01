"""Tokens that enter an agent's context per task: tool by tool (Claude Code with tool search) vs one run(code).

Usage: uv run scripts/codemode_bench.py [tasks.json] [scripts_dir, default scratch/bench/scripts, private like the tasks] > report.md
tasks.json holds recorded chains: [{id, question, calls: [{tool, args, result}]}] (private data, kept out of git).
scripts_dir/<id>.py holds the script a model would write for that task; it is run here against the recorded results.
Tokens are estimated as chars / 4 for both arms; schema discovery (tool search or stubs) is left out of both.
"""

import json
import sys
from pathlib import Path

import anyio
import mcp_types as types

from switchboard import codemode
from switchboard.shaping import pick

TASKS = Path(sys.argv[1] if len(sys.argv) > 1 else "scratch/bench/tasks.json")
SCRIPTS = Path(sys.argv[2] if len(sys.argv) > 2 else "scratch/bench/scripts")


def tokens(text: str) -> int:
    return -(-len(text) // 4)


def bare(tool: str) -> str:
    return tool.split("__", 2)[-1]


def parse(text: str):
    result = types.CallToolResult(content=[types.TextContent(type="text", text=text)])
    data, plain, _ = pick(result)
    return data if plain is None else plain


async def replay(task: dict, code: str) -> dict:
    recorded: dict[str, list[dict]] = {}
    for c in task["calls"]:
        recorded.setdefault(bare(c["tool"]), []).append(c)
    used: dict[str, int] = {}
    made = 0

    async def call(name: str, args: dict):
        nonlocal made
        made += 1
        hits = recorded.get(name) or []
        if not hits:
            raise KeyError(f"no recorded call for {name}")
        exact = [c for c in hits if c["args"] == args]
        pool = exact or hits
        i = used.get(name, 0)
        used[name] = i + 1
        return parse(pool[min(i, len(pool) - 1)]["result"])

    async def search(query: str, server: str):
        return []

    async def stubs(names: list[str]):
        return ""

    out = await codemode.run(code, call, search, stubs)
    out["calls"] = made
    return out


async def main() -> None:
    tasks = json.loads(TASKS.read_text())
    rows, total_a, total_b = [], 0, 0
    for task in tasks:
        a = sum(tokens(json.dumps({"name": c["tool"], "input": c["args"]})) + tokens(c["result"]) for c in task["calls"])
        script = SCRIPTS / f"{task['id']}.py"
        if not script.exists():
            rows.append((task["id"], task["question"], len(task["calls"]), a, None, "no script"))
            continue
        code = script.read_text()
        out = await replay(task, code)
        if "error" in out:
            rows.append((task["id"], task["question"], len(task["calls"]), a, None, out["error"][:60]))
            continue
        final = json.dumps(out["value"], separators=(",", ":"), ensure_ascii=False) if "value" in out else out["printed"]
        b = tokens(json.dumps({"name": "run", "input": {"code": code}})) + tokens(final)
        total_a, total_b = total_a + a, total_b + b
        rows.append((task["id"], task["question"], len(task["calls"]), a, b, f"{out['calls']} calls in script"))
    print("| task | question | calls | tool by tool (tokens) | run(code) (tokens) | saving | note |\n|---|---|---|---|---|---|---|")
    for id_, q, n, a, b, note in rows:
        save = f"{100 * (a - b) / a:.0f}%" if b is not None else "-"
        print(f"| {id_} | {q[:90]} | {n} | {a} | {b if b is not None else '-'} | {save} | {note} |")
    if total_a:
        print(f"\n**Total: {total_a} -> {total_b} tokens, saving {100 * (total_a - total_b) / total_a:.1f}%** "
              f"(estimate chars/4; {sum(1 for r in rows if r[4] is not None)} of {len(rows)} tasks measured)")


anyio.run(main)
