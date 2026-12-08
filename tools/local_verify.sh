#!/usr/bin/env bash
# Local verification on a developer machine (an arm64 Mac with Docker Desktop
# is what it was written on). It is not part of the VM flow.
#
#   tools/local_verify.sh rescore
#       Builds r8-crates, r8-scorer-rust and r8-tests natively from this repo
#       as :local images and scores a saved, known-complete port with them.
#       Expected: passed true, hidden 490/490, all 9 checks true.
#
#   tools/local_verify.sh smoke
#       Runs the PUBLISHED images (linux/amd64, emulated on arm64) end to end,
#       as on the VM: a real LiteLLM on this host (OpenRouter behind it) with
#       an sk-smoke-... master key written into R8_HOME/opencode.json, then the
#       runner's `doctor` and a short `run`, then checks the outcome:
#       an ok record, a leaderboard row, no key in runs/ or LEADERBOARD.md,
#       egress only to the LiteLLM host, and no per-attempt key file left.
#
# Settings (environment):
#   R8_HOME              default $HOME/r8-verify (outside the repo)
#   R8_SRC               the ai-model-lifecycle checkout holding the saved runs
#                        (default: ../ai-model-lifecycle/ai-model-lifecycle)
#   R8_OPUS_RECORD       the saved complete run record (rescore)
#   R8_KEY_FILE          the hidden-test age key, default ~/.config/r8-airgap/tests.key
#   R8_PG_IMAGE          rescore's postgres, default postgres:17-alpine (native)
#   R8_OPENROUTER_ENV    env file holding OPENROUTER_TOKEN=..., default $R8_SRC/.env
#   R8_SMOKE_UPSTREAM    LiteLLM model behind smoke-model, default openrouter/qwen/qwen3.8-flash;
#                        "mock": LiteLLM answers by itself (no upstream, no token, no spend)
#   R8_SMOKE_COST        opencode cost entry for it (USD per 1M tokens), JSON
#   R8_SMOKE_TIME_LIMIT  seconds, default 1200
#   R8_SMOKE_BUDGET      USD cap on upstream spend, default 5 (at most 5)
#   R8_SMOKE_DRY=1       smoke: print the generated LiteLLM config and stop
#                        (no Docker, no key file, no upstream call)
#   R8_RELEASE           image tag for smoke, default v1.2.0
#   R8_LITELLM_IMAGE     default ghcr.io/berriai/litellm:v1.110.3
#   R8_LITELLM_PORT      host port for LiteLLM (127.0.0.1 only), default 4000
#   PYTHON               default python3
#
# Secrets: nothing in this file holds a key, a token or a port.
#   - The hidden-test key is read from R8_KEY_FILE into the environment and
#     handed to containers by name (-e R8_TESTS_KEY), never on a command line.
#   - The OpenRouter token is copied by Python from R8_OPENROUTER_ENV into a
#     mode-600 env file in a private temp directory outside the repo, which
#     LiteLLM reads with --env-file; the directory is deleted on exit.
#   - The sk-smoke-... master key lives in this process's environment and in
#     R8_HOME/opencode.json (mode 600), which is deleted on exit.
#   - The port file used by rescore is deleted on exit.
#
# Spend cap (smoke): smoke-model's LiteLLM deployment carries
# `max_budget: $R8_SMOKE_BUDGET` with `budget_duration: 1d`. LiteLLM's router
# (RouterBudgetLimiting) checks it before every call from an in-memory
# counter, so it needs no database or Redis. Once the deployment's spend reaches the
# budget, LiteLLM refuses further calls (at most the one call in flight can
# overshoot). The counter starts at 0 with each fresh LiteLLM container, so the
# cap is per smoke run. The spend is LiteLLM's response_cost, which is computed
# from the per-token prices set explicitly on the deployment (from R8_SMOKE_COST),
# because LiteLLM's own price map has no entry for the OpenRouter model, and an
# unpriced model would count as $0. The proxy-wide `max_budget` is NOT used:
# LiteLLM does not enforce it without a database.
set -euo pipefail

REPO=$(cd "$(dirname "$0")/.." && pwd)
R8_HOME=${R8_HOME:-$HOME/r8-verify}
R8_SRC=${R8_SRC:-$(cd "$REPO/.." && pwd)/ai-model-lifecycle/ai-model-lifecycle}
R8_OPUS_RECORD=${R8_OPUS_RECORD:-$R8_SRC/runs/opus-5.5-cc-vs-glm-5.3/agentic/20261120T140449Z/claude-opus-5-5.r8_shogun_rust.20261120T140449Z.json}
R8_KEY_FILE=${R8_KEY_FILE:-$HOME/.config/r8-airgap/tests.key}
R8_OPENROUTER_ENV=${R8_OPENROUTER_ENV:-$R8_SRC/.env}
R8_SMOKE_UPSTREAM=${R8_SMOKE_UPSTREAM:-openrouter/qwen/qwen3.8-flash}
# OpenRouter's list price for qwen/qwen3.8-flash (USD per 1M tokens).
R8_SMOKE_COST=${R8_SMOKE_COST:-'{"input": 0.15, "output": 0.47, "cache": {"read": 0.016, "write": 0.15}}'}
R8_SMOKE_TIME_LIMIT=${R8_SMOKE_TIME_LIMIT:-1200}
R8_SMOKE_BUDGET=${R8_SMOKE_BUDGET:-5}
R8_RELEASE=${R8_RELEASE:-v1.2.0}
R8_LITELLM_IMAGE=${R8_LITELLM_IMAGE:-ghcr.io/berriai/litellm:v1.110.3}
PYTHON=${PYTHON:-python3}
REG=ghcr.io/abralock
LITELLM_NAME=r8-smoke-litellm
LITELLM_PORT=${R8_LITELLM_PORT:-4000}
SMOKE_MODEL=smoke-model

say() { printf '== %s\n' "$*"; }
die() { printf 'local_verify: %s\n' "$*" >&2; exit 1; }

load_tests_key() {
  [ -r "$R8_KEY_FILE" ] || die "no hidden-test key at $R8_KEY_FILE"
  R8_TESTS_KEY=$(cat "$R8_KEY_FILE")
  [ -n "$R8_TESTS_KEY" ] || die "$R8_KEY_FILE is empty"
  export R8_TESTS_KEY
}

# --------------------------------------------------------------------------- #
# rescore                                                                      #
# --------------------------------------------------------------------------- #
rescore() {
  [ -f "$R8_OPUS_RECORD" ] || die "no saved record at $R8_OPUS_RECORD"
  load_tests_key
  local arch port result
  arch=$(docker version -f '{{.Server.Arch}}')
  say "building r8-crates, r8-scorer-rust, r8-tests natively (linux/$arch) as :local"
  (cd "$REPO" &&
    docker build --platform "linux/$arch" -t r8-crates:local -f images/crates/Dockerfile . &&
    docker build --platform "linux/$arch" -t r8-scorer-rust:local \
      --build-arg CRATES_IMAGE=r8-crates:local -f images/scorer-rust/Dockerfile . &&
    docker build --platform "linux/$arch" -t r8-tests:local -f images/tests/Dockerfile .)

  mkdir -p "$R8_HOME"
  port="$R8_HOME/opus-port.txt"
  result="$R8_HOME/rescore.json"
  trap 'rm -f "'"$port"'"' EXIT
  (umask 077 && "$PYTHON" -I -c '
import json, sys
rec = json.load(open(sys.argv[1], encoding="utf-8"))
text = rec.get("output_text") or ""
if not text.strip():
    sys.exit("the record has no output_text")
open(sys.argv[2], "w", encoding="utf-8").write(text)
' "$R8_OPUS_RECORD" "$port")

  say "scoring the saved port with the :local images"
  local rc=0
  (cd "$REPO" &&
    R8_RUST_IMAGE=r8-scorer-rust:local R8_TEST_IMAGE=r8-tests:local \
    R8_PG_IMAGE="${R8_PG_IMAGE:-postgres:17-alpine}" \
    "$PYTHON" -m scorers.r8_scorer --output-file "$port" --model claude-opus-5-5) >"$result" || rc=$?
  rm -f "$port"
  say "scorer exit code $rc; result in $result"
  "$PYTHON" -I -c '
import json, sys
r = json.load(open(sys.argv[1], encoding="utf-8"))
d = r.get("details", {})
want = ["build", "rust_only", "own_tests", "starts", "auth", "crud", "permissions", "queries", "database"]
checks = r.get("checks", {})
print("passed:", r.get("passed"))
print("hidden: %s/%s" % (d.get("hidden_passed"), d.get("hidden_total")))
for k in want:
    print(f"  {k:12} {checks.get(k)}")
for k in ("hidden_auth", "hidden_crud", "hidden_permissions", "hidden_queries", "hidden_database", "start_s"):
    print(f"  {k:18} {d.get(k)}")
if r.get("reason"):
    print("reason:", r["reason"])
ok = (r.get("passed") is True and d.get("hidden_passed") == 490 and d.get("hidden_total") == 490
      and all(checks.get(k) is True for k in want))
print("rescore:", "ok" if ok else "FAILED")
sys.exit(0 if ok else 1)
' "$result"
}

# --------------------------------------------------------------------------- #
# smoke                                                                        #
# --------------------------------------------------------------------------- #
SMOKE_TMP=""
smoke_cleanup() {
  docker rm -f "$LITELLM_NAME" >/dev/null 2>&1 || true
  [ -n "$SMOKE_TMP" ] && rm -rf "$SMOKE_TMP"
  rm -f "$R8_HOME/opencode.json"           # holds the sk-smoke key
}

runner() {   # the runner exactly as the README runs it, with the key passed by name
  docker run --rm --platform linux/amd64 \
    -v /var/run/docker.sock:/var/run/docker.sock \
    -v "$R8_HOME:$R8_HOME" -e R8_HOME="$R8_HOME" \
    -e R8_TESTS_KEY \
    "$@"
}

smoke() {
  [ "$R8_SMOKE_UPSTREAM" = mock ] || [ -r "$R8_OPENROUTER_ENV" ] \
    || die "no env file with OPENROUTER_TOKEN at $R8_OPENROUTER_ENV (set R8_OPENROUTER_ENV)"
  "$PYTHON" -I -c 'import sys; b = float(sys.argv[1]); sys.exit(0 if 0 < b <= 5 else 1)' \
    "$R8_SMOKE_BUDGET" || die "R8_SMOKE_BUDGET must be > 0 and at most 5 (got $R8_SMOKE_BUDGET)"
  mkdir -p "$R8_HOME"
  [ ! -e "$R8_HOME/.r8.lock" ] || say "note: $R8_HOME/.r8.lock exists (a stale lock does not block)"
  trap smoke_cleanup EXIT
  SMOKE_TMP=$(mktemp -d "${TMPDIR:-/tmp}/r8-smoke.XXXXXX")
  chmod 700 "$SMOKE_TMP"

  local i
  SMOKE_KEY="sk-smoke-$(openssl rand -hex 16)"
  export SMOKE_KEY
  # LiteLLM's env file (the OpenRouter token and the master key) and its
  # config, both mode 600. The config holds no secret, only os.environ/ refs.
  # R8_SMOKE_UPSTREAM=mock: LiteLLM answers itself (mock_response), so the
  # whole path runs without an upstream or any spend; the budget and prices
  # are written the same way.
  (umask 077 && "$PYTHON" -I -c '
import os, re, sys
import json
env_file, upstream, out_dir, model, cost, budget = sys.argv[1:7]
cost = json.loads(cost)
lines = ["LITELLM_MASTER_KEY=" + os.environ["SMOKE_KEY"]]
params = [f"model: {upstream}", "api_key: os.environ/OPENROUTER_API_KEY"]
if upstream == "mock":
    params = ["model: openai/mock", "api_key: none",
              "mock_response: Nothing to do here. I am stopping now."]
# The spend cap (see the header): explicit USD-per-token prices, so that
# response_cost is never 0, and a per-deployment budget the router enforces.
cache = cost.get("cache") or {}
prices = {"input_cost_per_token": cost["input"], "output_cost_per_token": cost["output"],
          "cache_read_input_token_cost": cache.get("read", cost["input"])}
params += ["%s: %r" % (k, float(v) / 1e6) for k, v in prices.items()]
params += ["max_budget: %r" % float(budget), "budget_duration: 1d"]
if upstream != "mock":
    tok = None
    for line in open(env_file, encoding="utf-8"):
        m = re.match(r"\s*(?:export\s+)?OPENROUTER_TOKEN\s*=\s*(.*?)\s*$", line)
        if m:
            tok = m.group(1).strip("\"\x27")
    if not tok or len(tok) < 20:
        sys.exit(f"{env_file}: OPENROUTER_TOKEN is missing or a placeholder (set R8_OPENROUTER_ENV)")
    lines.append(f"OPENROUTER_API_KEY={tok}")
open(f"{out_dir}/litellm.env", "w", encoding="utf-8").write("\n".join(lines) + "\n")
cfg = ["model_list:", f"  - model_name: {model}", "    litellm_params:"]
cfg += [f"      {p}" for p in params]
cfg += ["litellm_settings:", "  drop_params: true",
        "general_settings:", "  master_key: os.environ/LITELLM_MASTER_KEY"]
open(f"{out_dir}/config.yaml", "w", encoding="utf-8").write("\n".join(cfg) + "\n")
' "$R8_OPENROUTER_ENV" "$R8_SMOKE_UPSTREAM" "$SMOKE_TMP" "$SMOKE_MODEL" "$R8_SMOKE_COST" "$R8_SMOKE_BUDGET")
  if [ "${R8_SMOKE_DRY:-}" = 1 ]; then
    say "dry run: LiteLLM config (spend cap \$$R8_SMOKE_BUDGET)"
    cat "$SMOKE_TMP/config.yaml"
    return 0
  fi
  load_tests_key

  say "pulling the published $R8_RELEASE images (linux/amd64)"
  for i in r8-runner:$R8_RELEASE r8-sandbox:$R8_RELEASE r8-egress:$R8_RELEASE \
           r8-scorer-rust:$R8_RELEASE r8-tests:$R8_RELEASE r8-postgres:17-alpine-$R8_RELEASE; do
    docker pull -q --platform linux/amd64 "$REG/$i"
  done
  docker pull -q "$R8_LITELLM_IMAGE"

  say "starting LiteLLM ($R8_LITELLM_IMAGE) on port $LITELLM_PORT: $SMOKE_MODEL -> $R8_SMOKE_UPSTREAM, budget \$$R8_SMOKE_BUDGET"
  docker rm -f "$LITELLM_NAME" >/dev/null 2>&1 || true
  docker run -d --name "$LITELLM_NAME" -p "127.0.0.1:$LITELLM_PORT:4000" \
    --env-file "$SMOKE_TMP/litellm.env" -v "$SMOKE_TMP/config.yaml:/app/config.yaml:ro" \
    "$R8_LITELLM_IMAGE" --config /app/config.yaml --port 4000 >/dev/null
  for i in $(seq 1 90); do
    curl -sf -o /dev/null "http://127.0.0.1:$LITELLM_PORT/health/liveliness" && break
    sleep 2
  done
  curl -sf -o /dev/null "http://127.0.0.1:$LITELLM_PORT/health/liveliness" \
    || { docker logs --tail 30 "$LITELLM_NAME" >&2; die "LiteLLM did not come up"; }

  say "one tiny completion through LiteLLM (the key and the model work)"
  "$PYTHON" -I -c '
import json, os, sys, urllib.request
req = urllib.request.Request(sys.argv[1], method="POST",
    data=json.dumps({"model": sys.argv[2], "max_tokens": 16,
                     "messages": [{"role": "user", "content": "Reply with: ok"}]}).encode(),
    headers={"Authorization": "Bearer " + os.environ["SMOKE_KEY"], "Content-Type": "application/json"})
r = json.load(urllib.request.urlopen(req, timeout=120))
print("  model:", r.get("model"), "usage:", r.get("usage"))
' "http://127.0.0.1:$LITELLM_PORT/v1/chat/completions" "$SMOKE_MODEL"

  say "writing $R8_HOME/opencode.json (mode 600)"
  (umask 077 && "$PYTHON" -I -c '
import json, os, sys
tpl = json.load(open(sys.argv[1], encoding="utf-8"))
p = tpl["providers"]["litellm"]
p["settings"] = {"baseURL": sys.argv[3], "apiKey": os.environ["SMOKE_KEY"]}
p["models"] = {sys.argv[4]: {
    "name": "Smoke (" + sys.argv[5].split("/")[-1] + ")",
    "limit": {"context": 262144, "output": 32000},
    "cost": [json.loads(sys.argv[6])],
    "variants": [{"id": "high", "body": {"reasoning_effort": "high"}}]}}
json.dump(tpl, open(sys.argv[2], "w", encoding="utf-8"), indent=2)
' "$REPO/config/opencode.json" "$R8_HOME/opencode.json" \
    "http://host.docker.internal:$LITELLM_PORT/v1" "$SMOKE_MODEL" "$R8_SMOKE_UPSTREAM" "$R8_SMOKE_COST")
  chmod 600 "$R8_HOME/opencode.json"

  say "doctor"
  runner "$REG/r8-runner:$R8_RELEASE" doctor

  say "run (cap ${R8_SMOKE_TIME_LIMIT}s)"
  local started rc=0
  started=$(date +%s)
  runner --name r8-smoke-run "$REG/r8-runner:$R8_RELEASE" \
    run --model "litellm/$SMOKE_MODEL" --variant high --time-limit "$R8_SMOKE_TIME_LIMIT" || rc=$?
  say "runner exit code $rc after $(( $(date +%s) - started ))s"

  say "checks"
  smoke_checks
}

smoke_checks() {
  local fail=0 rec hits
  rec=$(ls -t "$R8_HOME/runs/$SMOKE_MODEL"/*/*.r8_shogun_rust.*.json 2>/dev/null | head -n1 || true)
  [ -n "$rec" ] || die "no record under $R8_HOME/runs/$SMOKE_MODEL/"
  echo "record: $rec"
  "$PYTHON" -I -c '
import json, sys
r = json.load(open(sys.argv[1], encoding="utf-8"))
for k in ("ok", "error", "passed", "reason", "score", "hidden_passed", "hidden_total", "latency_s",
          "num_turns", "input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens",
          "cost_estimate_usd", "cost_reported_usd", "cost_from_prices_usd", "egress_hosts", "blocked_hosts"):
    if k in r:
        print(f"  {k:22} {r[k]}")
print("  checks:", json.dumps(r.get("checks")))
want = sys.argv[2]
ok = r.get("ok") is True and r.get("egress_hosts") == [want]
print("record:", "ok" if ok else "FAILED (want ok: true and egress_hosts == [%s])" % want)
sys.exit(0 if ok else 1)
' "$rec" host.docker.internal || fail=1

  echo "leaderboard row:"
  grep -F "Smoke (" "$R8_HOME/LEADERBOARD.md" || { echo "  no Smoke row"; fail=1; }

  hits=$(grep -rl -e "sk-smoke" -e "$SMOKE_KEY" "$R8_HOME/runs" "$R8_HOME/LEADERBOARD.md" 2>/dev/null || true)
  if [ -n "$hits" ]; then echo "key found in: $hits"; fail=1; else echo "key grep: no matches"; fi

  hits=$(find "$R8_HOME/work" -name opencode.json 2>/dev/null || true)
  if [ -n "$hits" ]; then echo "per-attempt key file left: $hits"; fail=1; else echo "per-attempt opencode.json: gone"; fi

  echo "smoke: $([ "$fail" = 0 ] && echo ok || echo FAILED)"
  return "$fail"
}

case "${1:-}" in
  rescore) rescore ;;
  smoke) smoke ;;
  *) echo "usage: $0 rescore|smoke" >&2; exit 2 ;;
esac
