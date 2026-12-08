#!/usr/bin/env bash
# Clean-install check: installs the latest published release as a stranger would and runs it once.
# Needs only bash, curl and Python 3.13+ (or uv). Reads nothing from a repo checkout. Exits 0 only if every step worked.
# Env: GH_TOKEN (optional, raises the API rate limit), OUTSIDER_WAIT_S (optional: give up waiting for the server after this many seconds).
set -euo pipefail

repo="Egoushka/switchboard"
fail() { echo "OUTSIDER-FAIL: $*" >&2; exit 1; }

work="$(mktemp -d)"
server_pid=""
cleanup() {
  [ -z "$server_pid" ] || kill "$server_pid" 2>/dev/null || true
  rm -rf "$work"
}
trap cleanup EXIT
export HOME="$work/home"
mkdir -p "$HOME" "$work/cwd" "$work/dl"
cd "$work/cwd"

command -v curl >/dev/null || fail "curl is required"
auth=()
[ -z "${GH_TOKEN:-}" ] || auth=(-H "Authorization: Bearer $GH_TOKEN")

# Python 3.13+: the system one, else one that uv provides.
py=""
if command -v python3 >/dev/null && python3 -c 'import sys; sys.exit(sys.version_info < (3, 13))'; then
  py="python3"
elif command -v uv >/dev/null; then
  uv venv --quiet --python 3.13 "$work/venv" || fail "uv could not provide Python 3.13"
  py="$work/venv/bin/python"
else
  fail "needs Python 3.13 or newer (or uv) on PATH"
fi
host_python="$(command -v python3 || echo "$py")"

echo "== latest release"
status="$(curl -sS -o "$work/release.json" -w '%{http_code}' "${auth[@]}" -H "Accept: application/vnd.github+json" \
  "https://api.github.com/repos/$repo/releases/latest")" || fail "could not reach the GitHub API"
case "$status" in
  200) ;;
  404) fail "$repo has no published release yet: nothing to install (this is a failure, not a skip)" ;;
  403 | 429) fail "GitHub API rate limit; set GH_TOKEN and retry" ;;
  *) fail "GitHub API answered $status" ;;
esac
# name, download URL and sha256 of the wheel asset, from the release JSON.
read -r tag name url digest < <("$host_python" - "$work/release.json" <<'PY'
import json, sys
release = json.load(open(sys.argv[1]))
wheels = [a for a in release.get("assets", []) if a["name"].endswith(".whl")]
if not wheels:
    sys.exit(f"OUTSIDER-FAIL: release {release.get('tag_name')} has no .whl asset")
a = wheels[0]
print(release["tag_name"], a["name"], a["browser_download_url"], (a.get("digest") or "").removeprefix("sha256:") or "none")
PY
) || exit 1
echo "release $tag, asset $name"

echo "== download and verify"
curl -fsSL "${auth[@]}" -o "$work/dl/$name" "$url" || fail "could not download $url"
[ "$digest" != "none" ] || fail "release $tag publishes no sha256 for $name; cannot verify the download"
actual="$("$host_python" -c 'import hashlib, sys; print(hashlib.sha256(open(sys.argv[1], "rb").read()).hexdigest())' "$work/dl/$name")"
[ "$actual" = "$digest" ] || fail "sha256 mismatch for $name"

echo "== install"
"$py" -m venv "$work/env" 2>/dev/null || uv venv --quiet --python "$py" "$work/env" || fail "could not create a virtualenv"
if [ -x "$work/env/bin/pip" ]; then
  "$work/env/bin/pip" install --quiet "$work/dl/$name" || fail "pip install failed"
else
  uv pip install --quiet --python "$work/env/bin/python" "$work/dl/$name" || fail "uv pip install failed"
fi
export PATH="$work/env/bin:$PATH"

echo "== version"
got="$(switchboard --version)"
echo "$got"
[ "$got" = "switchboard ${tag#v}" ] || fail "installed '$got' but the release is $tag"

echo "== first run"
free_port() { "$host_python" -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])'; }
port="$(free_port)"
metrics="$(free_port)"
cat > "$work/config.yaml" <<YAML
upstream: http://127.0.0.1:1
ingress_token_env: SWITCHBOARD_OUTSIDER_INGRESS
scopes:
  read: {upstream_route: /mcp/read, key_env: SWITCHBOARD_OUTSIDER_KEY, writes: "off"}
YAML
export SWITCHBOARD_CONFIG="$work/config.yaml" SWITCHBOARD_PORT="$port" SWITCHBOARD_METRICS_PORT="$metrics"
export SWITCHBOARD_OUTSIDER_INGRESS="outsider-ingress" SWITCHBOARD_OUTSIDER_KEY="outsider-key"
switchboard > "$work/server.log" 2>&1 &
server_pid=$!
deadline=""
[ -z "${OUTSIDER_WAIT_S:-}" ] || deadline=$((SECONDS + OUTSIDER_WAIT_S))  # unset: the caller's job timeout bounds the wait
until [ "$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$port/healthz" || true)" = "200" ]; do
  kill -0 "$server_pid" 2>/dev/null || { cat "$work/server.log" >&2; fail "switchboard exited during start"; }
  [ -z "$deadline" ] || [ "$SECONDS" -lt "$deadline" ] || { cat "$work/server.log" >&2; fail "switchboard did not answer /healthz in time"; }
  sleep 1
done
echo "healthz ok"
code="$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$port/mcp/read")"
[ "$code" = "401" ] || fail "/mcp/read without the bearer answered $code, expected 401"
echo "bearer required ok"

echo "== doctor"
switchboard doctor
