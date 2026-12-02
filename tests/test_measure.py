import io
import json
import socket
import sys
from contextlib import asynccontextmanager
from pathlib import Path

import anyio
import pytest
import uvicorn
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings

from switchboard import measure

SECRET = "sk-live-9f8e7d6c5b4a"
FAKE_STDIO = str(Path(__file__).parent / "fake_mcp_stdio.py")

# Hand computation: len(name) + len(description) + len(compact schema JSON), tokens = chars / 4 rounded.
ECHO = (
    len("alpha_echo")
    + len("Echo the text back.")
    + len(
        '{"type":"object","properties":{"text":{"title":"Text","type":"string"}},"required":["text"],"title":"alpha_echoArguments"}'
    )
)
COUNT = (
    len("alpha_count")
    + len("Count the words in a text.")
    + len(
        '{"type":"object","properties":{"text":{"title":"Text","type":"string"},'
        '"limit":{"default":10,"title":"Limit","type":"integer"}},"required":["text"],"title":"alpha_countArguments"}'
    )
)
PING = len("beta_ping") + len("Ping.") + len('{"type":"object","properties":{},"title":"pingArguments"}')
WHOAMI = len("beta_whoami") + len("Who am I.") + len('{"type":"object","properties":{},"title":"whoamiArguments"}')


def http_app():
    server = MCPServer("fake-http")

    @server.tool(name="beta_ping", description="Ping.")
    def ping() -> str:
        return "pong"

    @server.tool(name="beta_whoami", description="Who am I.")
    def whoami() -> str:
        return "me"

    app = server.streamable_http_app(
        streamable_http_path="/mcp", transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False)
    )

    class Guard:
        async def __call__(self, scope, receive, send):
            if scope["type"] == "http":
                auth = dict(scope["headers"]).get(b"authorization", b"").decode()
                if auth != f"Bearer {SECRET}":
                    await send({"type": "http.response.start", "status": 401, "headers": []})
                    await send({"type": "http.response.body", "body": f"bad token, got {auth}".encode()})
                    return
            await app(scope, receive, send)

    return Guard(), app


@asynccontextmanager
async def serving():
    guard, app = http_app()
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    uv = uvicorn.Server(uvicorn.Config(guard, log_level="warning", lifespan="off"))
    async with app.router.lifespan_context(app), anyio.create_task_group() as tg:
        tg.start_soon(uv.serve, [sock])
        with anyio.fail_after(10):
            while not uv.started:
                await anyio.sleep(0.02)
        yield f"http://127.0.0.1:{sock.getsockname()[1]}/mcp"
        uv.should_exit = True


def write(tmp_path, servers):
    path = tmp_path / "mcp.json"
    path.write_text(json.dumps({"mcpServers": servers}))
    return path


def stdio_entry():
    return {"command": sys.executable, "args": [FAKE_STDIO]}


async def run_measure(path, *extra):
    out = io.StringIO()
    code = await anyio.to_thread.run_sync(lambda: measure.main([str(path), *extra], env={}, stdout=out))
    return code, out.getvalue()


@pytest.mark.anyio
async def test_counts_and_tokens_equal_the_hand_computation(tmp_path):
    async with serving() as url:
        path = write(
            tmp_path,
            {
                "alpha": stdio_entry(),
                "beta": {"type": "http", "url": url, "headers": {"Authorization": f"Bearer {SECRET}"}},
            },
        )
        code, text = await run_measure(path, "--json")
    assert code == 0
    report = json.loads(text)
    servers = {s["server"]: s for s in report["servers"]}
    assert servers["alpha"]["tools"] == 2 and servers["alpha"]["tokens"] == round((ECHO + COUNT) / 4)
    assert servers["beta"]["tools"] == 2 and servers["beta"]["tokens"] == round((PING + WHOAMI) / 4)
    assert report["total_tools"] == 4
    assert report["total_tokens"] == round((ECHO + COUNT + PING + WHOAMI) / 4)
    assert [h["tool"] for h in report["heaviest"]] == ["alpha_count", "alpha_echo", "beta_whoami", "beta_ping"]
    assert [h["tokens"] for h in report["heaviest"]] == [round(c / 4) for c in (COUNT, ECHO, WHOAMI, PING)]
    sb = report["switchboard"]
    assert sb["meta_tools"] == 5
    assert sb["tokens"] == sb["meta_tool_tokens"] + sb["typical_search_tokens"]
    assert report["saving_percent"] == round(100 * (1 - sb["tokens"] / report["total_tokens"]), 1)


@pytest.mark.anyio
async def test_the_text_report_lists_servers_total_heaviest_and_the_saving(tmp_path):
    path = write(tmp_path, {"alpha": stdio_entry()})
    code, text = await run_measure(path)
    assert code == 0
    assert "alpha" in text and "total" in text and "Heaviest tools:" in text and "Behind switchboard:" in text
    assert "characters / 4" in text and "alpha_count (alpha)" in text and "saving" in text


@pytest.mark.anyio
async def test_a_secret_in_a_header_never_appears_anywhere(tmp_path, capfd):
    async with serving() as url:
        # The right token reaches the server; the wrong one makes the server echo what it got back in its 401 body.
        good = {"type": "http", "url": url, "headers": {"Authorization": f"Bearer {SECRET}", "X-Api-Key": SECRET}}
        wrong = {"type": "http", "url": url, "headers": {"Authorization": f"Bearer {SECRET}-wrong"}}
        leaky_env = {"command": "/nonexistent/" + SECRET, "args": [SECRET], "env": {"API_TOKEN": SECRET}}
        path = write(tmp_path, {"good": good, "wrong": wrong, "leaky": leaky_env})
        code, text = await run_measure(path)
        code_json, as_json = await run_measure(path, "--json")
    err = capfd.readouterr()
    assert code == 0 and code_json == 0
    for stream in (text, as_json, err.out, err.err):
        assert SECRET not in stream
    assert "good" in text and "wrong" in text and "unreachable" in text


def test_scrub_removes_bearer_tokens_env_secrets_and_url_credentials():
    spec = measure.ServerSpec(
        "x",
        "http",
        url=f"https://user:{SECRET}@host/mcp?api_key=abc123",
        headers={"Authorization": f"Bearer {SECRET}"},
        env={"GITHUB_TOKEN": "ghp_zzz", "LOG": "debug"},
    )
    text = measure.scrub(f"{SECRET} abc123 ghp_zzz debug", spec.secrets())
    assert SECRET not in text and "abc123" not in text and "ghp_zzz" not in text and "debug" in text


@pytest.mark.anyio
async def test_an_unreachable_server_exits_zero_with_a_reason_and_the_rest_still_count(tmp_path):
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    path = write(
        tmp_path,
        {
            "alpha": stdio_entry(),
            "down": {"type": "http", "url": f"http://127.0.0.1:{port}/mcp"},
            "missing": {"command": "/nonexistent/server"},
            "nourl": {"type": "http"},
        },
    )
    code, text = await run_measure(path)
    assert code == 0
    lines = {
        line.split()[0]: line for line in text.splitlines() if line.startswith(("alpha", "down", "missing", "nourl"))
    }
    assert "unreachable:" in lines["down"] and "unreachable:" in lines["missing"] and "unreachable:" in lines["nourl"]
    assert "unreachable" not in lines["alpha"]
    _, as_json = await run_measure(path, "--json")
    assert [s["error"] is not None for s in json.loads(as_json)["servers"]] == [False, True, True, True]


@pytest.mark.anyio
async def test_a_silent_server_is_given_up_on_after_the_timeout(tmp_path):
    path = write(tmp_path, {"mute": {"command": sys.executable, "args": ["-c", "import time; time.sleep(60)"]}})
    code, text = await run_measure(path, "--timeout", "1")
    assert code == 0 and "no answer within 1s" in text


def test_every_client_config_shape_is_read():
    env = {"HOME_DIR": "/h", "TOKEN": "t"}
    docs = {
        "claude code": {"mcpServers": {"a": {"command": "npx", "args": ["-y", "pkg"], "env": {"K": "${TOKEN}"}}}},
        "claude.json": {"projects": {"/p": {"mcpServers": {"a": {"type": "http", "url": "https://h/mcp"}}}}},
        "opencode": {"mcp": {"a": {"type": "local", "command": ["node", "x.js"], "environment": {"K": "v"}}}},
        "opencode remote": {"mcp": {"a": {"type": "remote", "url": "https://h/mcp", "headers": {"A": "$TOKEN"}}}},
        "sse": {"mcpServers": {"a": {"type": "sse", "url": "https://h/sse"}}},
    }
    kinds = {}
    for label, doc in docs.items():
        ((name, raw),) = measure._entries(doc).items()
        kinds[label] = measure.parse_server(name, raw, env)
    assert (kinds["claude code"].kind, kinds["claude code"].env) == ("stdio", {"K": "t"})
    assert kinds["claude.json"].kind == "http"
    assert (kinds["opencode"].command, kinds["opencode"].args) == ("node", ["x.js"])
    assert kinds["opencode remote"].headers == {"A": "t"}
    assert kinds["sse"].kind == "sse"
    with pytest.raises(measure.ConfigProblem, match="NOPE is not set"):
        measure.parse_server("a", {"command": "x", "args": ["${NOPE}"]}, {})


def test_a_missing_config_is_an_error_not_a_crash(tmp_path, capsys):
    assert measure.main([], env={}, cwd=tmp_path, home=tmp_path) == 2
    assert "No MCP client config found" in capsys.readouterr().err
