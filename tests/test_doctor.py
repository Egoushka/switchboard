import subprocess
import sys
from pathlib import Path

from switchboard import __version__, doctor

TOKEN = "7123456789:AAHfakeTelegramTokenThatMustNotLeak_abc"
KEY = "sk-live-FAKEgatewaykey0123456789abcdef"
INGRESS = "ingress-FAKE-0123456789-abcdefghijklmnop"
PASSWORD = "hunter2-fake-password"
HOME = str(Path.home())

CONFIG = f"""\
upstream: http://admin:{PASSWORD}@gateway.tail1234.ts.net:3000
ingress_token_env: SB_INGRESS
approval: {{telegram_token_env: SB_TG, approver_id_env: SB_APPROVER}}
scopes:
  rw: {{upstream_route: /mcp/rw, key_env: SB_KEY, writes: approve}}
  leaky: {{upstream_route: /mcp/x, key_env: {KEY}, writes: "off"}}
servers:
  oura: {{about: "Oura ring on 100.64.3.9 and 192.168.1.20, kept in {HOME}/private"}}
"""
ENV = {
    "SB_INGRESS": INGRESS,
    "SB_TG": TOKEN,
    "SB_APPROVER": "424242424",
    "SB_KEY": KEY,
    "SWITCHBOARD_TELEGRAM_API": f"http://bot:{PASSWORD}@10.0.0.7:8081",
}


def run(tmp_path, config, env):
    path = tmp_path / "config.yaml"
    path.write_text(config)
    env = {**env, "SWITCHBOARD_CONFIG": str(path)}
    out: list[str] = []
    code = doctor.main([], env, out.append)
    return code, "".join(out)


def test_report_sections_and_exit_zero_when_every_check_passes(tmp_path):
    config = "upstream: http://gw:3000\ningress_token_env: SB_INGRESS\nscopes:\n  ro: {upstream_route: /mcp/ro, key_env: SB_KEY, writes: 'off'}\n"
    code, text = run(tmp_path, config, {"SB_INGRESS": "a", "SB_KEY": "b"})
    assert code == 0, text
    for heading in ("### Tool", "### Platform", "### Configuration", "### Checks"):
        assert heading in text
    assert f"version: {__version__}" in text and "commit:" in text and "arch:" in text and "runtime:" in text
    assert "- SB_KEY: set" in text and "- SWITCHBOARD_PORT: not set" in text
    assert "fail" not in text


def test_exit_one_and_the_reason_when_a_check_fails(tmp_path):
    config = "upstream: http://gw:3000\ningress_token_env: SB_INGRESS\nscopes:\n  ro: {upstream_route: /mcp/ro, key_env: SB_KEY, writes: 'off'}\n"
    code, text = run(tmp_path, config, {"SB_KEY": "b"})
    assert code == 1
    assert "- fail: config: " in text and "SB_INGRESS" in text and "- SB_INGRESS: not set" in text


def test_a_missing_config_file_fails(tmp_path):
    out: list[str] = []
    code = doctor.main([], {"SWITCHBOARD_CONFIG": str(tmp_path / "nope.yaml")}, out.append)
    assert code == 1 and "- fail: config file" in "".join(out)


def test_a_bad_port_fails(tmp_path):
    config = "upstream: http://gw:3000\ningress_token_env: SB_INGRESS\nscopes:\n  ro: {upstream_route: /mcp/ro, key_env: SB_KEY, writes: 'off'}\n"
    code, text = run(tmp_path, config, {"SB_INGRESS": "a", "SB_KEY": "b", "SWITCHBOARD_PORT": "http"})
    assert code == 1 and "- fail: ports" in text


def test_planted_secrets_never_appear_in_the_output(tmp_path):
    for config, env in ((CONFIG, ENV), (CONFIG, {})):  # secrets set, and the same config with nothing set
        code, text = run(tmp_path, config, env)
        assert code in (0, 1)
        for secret in (
            TOKEN,
            KEY,
            INGRESS,
            PASSWORD,
            "424242424",
            "100.64.3.9",
            "192.168.1.20",
            "10.0.0.7",
            "tail1234",
            "ts.net",
        ):
            assert secret not in text, f"{secret!r} leaked:\n{text}"
        assert HOME not in text or HOME == "/"


def test_redact_covers_each_class():
    text = (
        f"{HOME}/x https://u:p@example.com/a http://svc.lab:1 http://nas:80 http://100.101.102.103:9 "
        "172.20.0.4 api.telegram.org 7123456789:AAHfakeTelegramTokenThatMustNotLeak_abc Bearer abc.def"
    )
    out = doctor.redact(text, HOME)
    assert out.startswith("~/x ")
    for gone in ("u:p", "svc.lab", "nas", "100.101", "172.20", "7123456789", "abc.def"):
        assert gone not in out
    assert "api.telegram.org" in out and "example.com" in out


def test_cli_entry_points():
    version = subprocess.run(
        [sys.executable, "-m", "switchboard", "--version"], capture_output=True, text=True, check=False
    )
    assert version.returncode == 0 and version.stdout.strip() == f"switchboard {__version__}"
    bad = subprocess.run(
        [sys.executable, "-m", "switchboard", "doctor"],
        capture_output=True,
        text=True,
        check=False,
        env={"SWITCHBOARD_CONFIG": "/nonexistent/config.yaml", "PATH": ""},
    )
    assert bad.returncode == 1 and "### Checks" in bad.stdout
