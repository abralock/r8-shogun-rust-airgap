#!/usr/bin/env bash
# Usage: tests/image/runner_image.sh IMAGE
# Checks r8-runner. Last line: "runner image: ok".
#   - entrypoint `r8`, STOPSIGNAL SIGTERM, linux/amd64, the pinned docker CLI
#   - the paths the harness resolves exist in the image: the case (prompt.md,
#     schema.sql), the example template (/opt/r8/opencode.json and config/),
#     the scorer's selftest stub; R8_HOME/opencode.json wins over the baked one
#   - no `sk-` key in /opt/r8 apart from the example's placeholder
#   - no plaintext hidden tests: hidden_fs_check.sh finds nothing, and
#     layer_scan.sh finds no names or markers in any layer (positive control:
#     "R8_TESTS_KEY missing", which harness/cli.py contains)
#   - `r8 doctor` the way the README runs it (Docker socket, R8_HOME mounted at
#     the same path) with a dummy LiteLLM and no R8_TESTS_KEY: every check is
#     ok except the key, which fails with exactly "R8_TESTS_KEY missing ...".
#     The five images it checks must be present or pullable; R8_*_IMAGE
#     overrides set in this shell are passed through.
set -u
IMAGE="${1:?usage: $0 IMAGE}"
here=$(cd "$(dirname "$0")" && pwd)
DOCKER_VERSION=29.10.1
failures=0
pass() { echo "ok   $1"; }
fail() { echo "FAIL $1"; [ -n "${2:-}" ] && printf '%s\n' "$2" | tail -n 30 | sed 's/^/     /'
         failures=$((failures + 1)); }
expect() { # LABEL WANT GOT
  if [ "$2" = "$3" ]; then pass "$1: $3"; else fail "$1" "want: $2"$'\n'"got:  $3"; fi; }

expect "entrypoint" '["r8"]' "$(docker image inspect -f '{{json .Config.Entrypoint}}' "$IMAGE")"
expect "stop signal" SIGTERM "$(docker image inspect -f '{{.Config.StopSignal}}' "$IMAGE")"
expect "architecture" amd64 "$(docker image inspect -f '{{.Architecture}}' "$IMAGE")"

out=$(docker run --rm --platform linux/amd64 "$IMAGE" --help 2>&1); rc=$?
if [ "$rc" = 0 ] && grep -q 'doctor' <<<"$out"; then pass "r8 --help lists the commands"
else fail "r8 --help (rc=$rc)" "$out"; fi

out=$(docker run --rm --platform linux/amd64 --entrypoint docker "$IMAGE" --version 2>&1)
case "$out" in "Docker version $DOCKER_VERSION,"*) pass "docker CLI: $out" ;;
  *) fail "docker CLI $DOCKER_VERSION" "$out" ;; esac

out=$(docker run --rm -i --platform linux/amd64 --network none --entrypoint python "$IMAGE" - <<'PY' 2>&1
import json, os, tempfile
from pathlib import Path
from harness import agentic, config
from scorers import r8_scorer

def check(label, cond):
    print(("ok   " if cond else "FAIL ") + label)

check(f"CASE_DIR {agentic.CASE_DIR} has prompt.md",
      agentic.CASE_DIR == Path("/opt/r8/cases/r8_shogun_rust")
      and (agentic.CASE_DIR / "prompt.md").is_file())
check("task prompt renders from the case", "# The task" in agentic.system_text()
      and len(agentic.task_prompt()) > 500)
check(f"scorer schema {r8_scorer.SCHEMA}", r8_scorer.SCHEMA.is_file())
check("scorer selftest stub", (r8_scorer.SELFTEST / "stub" / "Cargo.toml").is_file())
check(f"REPO_TEMPLATE {config.REPO_TEMPLATE}",
      config.REPO_TEMPLATE == Path("/opt/r8/config/opencode.json") and config.REPO_TEMPLATE.is_file())
with tempfile.TemporaryDirectory() as home:
    t = config.load_template(Path(home))
    check(f"empty R8_HOME uses the baked {config.source(t)}",
          config.source(t) == "/opt/r8/opencode.json" and "claude-opus-5-5" in config.models(t))
    own = {"providers": {"litellm": {"settings": {"baseURL": "https://llm.corp/v1",
                                                  "apiKey": "sk-x"},
                                     "models": {"internal-coder": {"name": "Internal"}}}}}
    (Path(home) / "opencode.json").write_text(json.dumps(own))
    t = config.load_template(Path(home))
    check("R8_HOME/opencode.json wins over the baked template",
          config.source(t) == f"{home}/opencode.json" and list(config.models(t)) == ["internal-coder"])
PY
)
echo "$out"
failures=$((failures + $(grep -c '^FAIL' <<<"$out")))
grep -q '^ok   R8_HOME/opencode.json wins' <<<"$out" || fail "path checks did not all run"

keys=$(docker run --rm --platform linux/amd64 --entrypoint sh "$IMAGE" -c \
  "grep -rEoh 'sk-[A-Za-z0-9_-]+' /opt/r8 --exclude-dir=__pycache__ | sort -u | grep -vx 'sk-REPLACE_ME' || true" 2>&1)
if [ -z "$keys" ]; then pass "no sk- key in /opt/r8 (only the sk-REPLACE_ME placeholder)"
else fail "sk- strings in /opt/r8" "$keys"; fi

found=$("$here/hidden_fs_check.sh" "$IMAGE" 2>&1); rc=$?
if [ "$rc" = 0 ] && [ -z "$found" ]; then pass "no hidden-test files in the filesystem (find printed nothing)"
else fail "hidden-test files in the filesystem (rc=$rc)" "$found"; fi
scan=$("$here/layer_scan.sh" "$IMAGE" "R8_TESTS_KEY missing" 2>&1); rc=$?
echo "$scan"
[ "$rc" = 0 ] || fail "layer scan (rc=$rc)"

# doctor, as the README runs it, against a dummy LiteLLM and without the key.
home=$(mktemp -d "${RUNNER_TEMP:-/tmp}/r8home.XXXXXX")
home=$(cd "$home" && pwd -P)
trap 'rm -rf "$home"' EXIT
cat > "$home/opencode.json" <<'JSON'
{
  "providers": {
    "litellm": {
      "name": "LiteLLM",
      "package": "aisdk:@ai-sdk/openai-compatible",
      "settings": {"baseURL": "https://litellm.ci.invalid/v1", "apiKey": "sk-ci-dummy"},
      "models": {"ci-model": {"name": "CI model"}}
    }
  }
}
JSON
pass_env=()
for v in R8_SANDBOX_IMAGE R8_EGRESS_IMAGE R8_RUST_IMAGE R8_TEST_IMAGE R8_PG_IMAGE; do
  [ -n "${!v:-}" ] && pass_env+=(-e "$v")
done
doc=$(env -u R8_TESTS_KEY docker run --rm --platform linux/amd64 \
  -v /var/run/docker.sock:/var/run/docker.sock -v "$home:$home" -e R8_HOME="$home" \
  ${pass_env[@]+"${pass_env[@]}"} "$IMAGE" doctor 2>&1); rc=$?
echo "--- r8 doctor (exit $rc)"; echo "$doc"; echo "---"
key_line="FAIL R8_TESTS_KEY decrypts the hidden tests: R8_TESTS_KEY missing (pass -e R8_TESTS_KEY with the hidden-test key)"
expect "doctor exit code" 2 "$rc"
expect "doctor's only non-ok check" "$key_line" "$(grep -v '^ok   ' <<<"$doc" | grep -v '^doctor: ')"
expect "doctor summary" "doctor: 1 problem(s)" "$(tail -n1 <<<"$doc")"
for want in "ok   Docker socket reachable: server " \
            "ok   opencode.json template: via litellm.ci.invalid ($home/opencode.json)" \
            "ok   R8_HOME same path on the host: $home"; do
  if grep -qF "$want" <<<"$doc"; then pass "doctor: ${want#ok   }"; else fail "doctor line: $want"; fi
done
expect "doctor: images ok" 5 "$(grep -c '^ok   image ' <<<"$doc")"
if [ -z "$(ls -A "$home" | grep -vx opencode.json)" ]; then pass "doctor left R8_HOME clean"
else fail "doctor left files in R8_HOME" "$(ls -A "$home")"; fi

if [ "$failures" = 0 ]; then echo "runner image: ok"; else echo "runner image: FAIL ($failures checks)"; exit 1; fi
