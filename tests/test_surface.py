"""The public surface: the MCP tool names and the CLI verbs, read from the code.

Changing either changes what agents and the gateway see. Update the expected lists here
deliberately, and bump the version by the rule in context/ai-setup/versions.toml: a new
tool or verb is a minor, a removed or renamed one is a major.
"""

import ast
import inspect
import textwrap

import pytest
from mcp.server.mcpserver import MCPServer

from switchboard import __main__ as entry
from switchboard.catalog import render_catalog
from switchboard.config import Approval, Config, Results, Scope
from switchboard.server import ScopeTools, register

EXPECTED_TOOLS = ["search", "describe", "read", "run", "write", "more"]
EXPECTED_VERBS = ["--version", "version", "doctor", "measure"]

TOOL_MESSAGE = (
    "The MCP tool surface changed. If this is intended, update EXPECTED_TOOLS in "
    "tests/test_surface.py deliberately and bump the version: a new tool is a minor, "
    "a removed or renamed one is a major (context/ai-setup/versions.toml)."
)
VERB_MESSAGE = (
    "The CLI verb surface changed. If this is intended, update EXPECTED_VERBS in "
    "tests/test_surface.py deliberately and bump the version: a new verb is a minor, "
    "a removed or renamed one is a major (context/ai-setup/versions.toml)."
)


@pytest.mark.anyio
async def test_mcp_tool_names_are_the_public_surface():
    # The widest scope: code mode on and writes approved, so every tool is registered.
    scope = Scope("surface", "/", "", True, 1.0, "on")
    cfg = Config(
        upstream="",
        ingress_token="",
        approval=Approval("", 0, 1.0),
        results=Results(),
        scopes={"surface": scope},
        servers={},
    )
    server = MCPServer("switchboard-surface")
    register(server, ScopeTools(cfg, scope, None, None, None, object()), render_catalog({}, {}))  # type: ignore[arg-type]
    names = [t.name for t in await server.list_tools()]
    assert names == EXPECTED_TOOLS, TOOL_MESSAGE


def test_cli_verbs_are_the_public_surface():
    # The verbs are the literals main() compares with sys.argv[1:2]; read them from its source.
    tree = ast.parse(textwrap.dedent(inspect.getsource(entry.main)))
    verbs: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Compare) or ast.unparse(node.left) != "sys.argv[1:2]":
            continue
        for comp in node.comparators:
            # `in (["--version"], ["version"])` nests lists; `== ["doctor"]` does not.
            items = comp.elts if isinstance(comp, (ast.List, ast.Tuple)) else [comp]
            for item in items:
                leaves = item.elts if isinstance(item, (ast.List, ast.Tuple)) else [item]
                verbs += [i.value for i in leaves if isinstance(i, ast.Constant) and isinstance(i.value, str)]
    assert verbs == EXPECTED_VERBS, VERB_MESSAGE
