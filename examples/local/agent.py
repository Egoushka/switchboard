"""Play the agent: the calls a model would make through switchboard, printed with their answers."""

import html
import json
import re

import anyio
import httpx2
from mcp.client import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.shared._httpx_utils import create_mcp_http_client

SCRIPT = """
todos = {}
for name in ["kitchen", "garden", "recipes"]:
    text = call("files_read_text_file", path=name + ".md")["content"]
    todos[name] = [line[11:] for line in text.splitlines() if "TODO" in line]
result = todos
"""


def note(name: str) -> dict:
    return {"entities": [{"name": name, "entityType": "task", "observations": ["from the notes"]}]}


CALLS = [
    ("search", {"query": "read a text file", "limit": 3}),
    ("run", {"code": SCRIPT}),
    ("write", {"tool": "memory_create_entities", "args": note("Fix the gate"), "reason": "keep the open task"}),
    ("write", {"tool": "memory_create_entities", "args": note("deny-me"), "reason": "the person says no"}),
    ("read", {"tool": "memory_read_graph", "query": "entities[].name"}),
]


async def main() -> None:
    headers = {"Authorization": "Bearer demo-token"}
    async with (
        create_mcp_http_client(headers=headers) as http,
        Client(streamable_http_client("http://127.0.0.1:8000/mcp/work", http_client=http)) as agent,
    ):
        print("tools the agent sees:", ", ".join(t.name for t in (await agent.list_tools()).tools))
        for tool, args in CALLS:
            shown = "..." if tool == "run" else json.dumps(args)
            print(f"\n> {tool} {shown}")
            answer = await agent.call_tool(tool, args)
            print(("error: " if answer.is_error else "") + answer.content[0].text)
    async with httpx2.AsyncClient() as phone:
        first = (await phone.get("http://127.0.0.1:8081/log")).json()["messages"][0]
    shown = html.unescape(re.sub(r"</?(b|i|pre)>", "", first))  # Telegram renders these tags
    print("\n--- what the approver's phone showed for the first write ---\n" + shown)


anyio.run(main)
