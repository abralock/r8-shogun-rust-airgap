#!/usr/bin/env bash
# Usage: tests/image/sandbox_offline.sh IMAGE
# Checks the r8 sandbox with no network at all (docker --network none), the
# way the harness starts it: an empty /work, GATE1_POSTGRES=1, the command run
# by the entrypoint as user agent. Last line: "sandbox offline: ok".
#   - entrypoint: seeds an empty /work (and only an empty one), starts
#     PostgreSQL, runs the command as agent in /work, handles the cargo mirror switch
#   - opencode 2.2.5 loads the LiteLLM provider (tests/image/opencode-min.json)
#     and completes a turn against a local mock of LiteLLM, with no fetch errors;
#     its grep and glob tools run on the image's ripgrep (no download attempt)
#   - source-only (v1.1.0+): no JVM, no Maven, no .jar/.war/.ear/.class file
#     anywhere in the image, label r8.java.reference=none, and AGENTS.md says
#     the original cannot be run (the jars are what corporate scanners reject)
#   - cargo new + cargo add axum + cargo build work from the local registry
set -u
IMAGE="${1:?usage: $0 IMAGE}"
here=$(cd "$(dirname "$0")" && pwd)
name="r8-sandbox-test-$$"
failures=0
tmp=$(mktemp -d)
cleanup() { docker rm -f "$name" >/dev/null 2>&1 || true; rm -rf "$tmp"; }
trap cleanup EXIT

pass() { echo "ok   $1"; }
fail() { echo "FAIL $1"; [ -n "${2:-}" ] && printf '%s\n' "$2" | tail -n 25 | sed 's/^/     /'
         failures=$((failures + 1)); }
# check LABEL CMD...: passes when CMD exits 0
check() { local label=$1 out; shift
          if out=$("$@" 2>&1); then pass "$label"; else fail "$label" "$out"; fi; }
# as agent in /work, like the harness's command (docker exec skips the entrypoint;
# it already ran when the container started)
ag() { docker exec -u agent -w /work "$name" sh -c "$1"; }
OC_ENV=(-e OPENCODE_CONFIG=/t/opencode-min.json -e OPENCODE_DISABLE_MODELS_FETCH=1
        -e OPENCODE_DISABLE_AUTOUPDATE=1 -e OPENCODE_DISABLE_PROJECT_CONFIG=1
        -e OPENCODE_DISABLE_CLAUDE_CODE=1)
oc() { docker exec -u agent -w /work "${OC_ENV[@]}" "$name" sh -c "$1"; }

# -- the container, started as the harness starts it --------------------------
if ! docker run -d --name "$name" --network none -e GATE1_POSTGRES=1 -v "$here:/t:ro" \
        "$IMAGE" sh -c 'id -un > /tmp/entry-user; pwd >> /tmp/entry-user; exec sleep infinity' \
        >/dev/null; then
    echo "sandbox offline: FAIL (container did not start)"; exit 1
fi
for _ in $(seq 1 120); do
    docker exec "$name" test -s /tmp/entry-user 2>/dev/null && break
    [ "$(docker inspect -f '{{.State.Running}}' "$name" 2>/dev/null)" = true ] || break
    sleep 1
done
check "entrypoint runs the command as agent in /work" \
    sh -c "[ \"\$(docker exec $name cat /tmp/entry-user | tr '\n' ' ')\" = 'agent /work ' ]"

# -- workspace seed --------------------------------------------------------------
check "/work seeded: AGENTS.md, schema.sql, reference/ (shogun-core, reference-app)" \
    ag 'test -f AGENTS.md && test -f schema.sql &&
        test -f reference/shogun-core/shogun-core-main/pom.xml &&
        test -f reference/reference-app/pom.xml && test -f reference/reference-app/R8_PATCHES.md &&
        test ! -e reference/shogun-core/.git && touch rust-probe && rm rust-probe'
mkdir -p "$tmp/ws" && echo keep > "$tmp/ws/keep.txt"
check "a non-empty /work is left as it is" \
    sh -c "docker run --rm --network none -v '$tmp/ws:/work' '$IMAGE' sh -c 'ls -A' | tr '\n' ' ' | grep -qx 'keep.txt '"

# -- PostgreSQL ------------------------------------------------------------------
check "PostgreSQL 17 up (GATE1_POSTGRES=1), agent can createdb" \
    ag 'psql -tAc "show server_version" | grep -q "^17\." && createdb probe && dropdb probe'

# -- toolchains --------------------------------------------------------------------
check "opencode --version is opencode v2.2.5" \
    sh -c "[ \"\$(docker exec -u agent $name opencode --version)\" = 'opencode v2.2.5' ]"
check "source-only: no java, javac or mvn, no JDK directory, no ~/.m2" \
    ag '! command -v java && ! command -v javac && ! command -v mvn &&
        test ! -e /usr/lib/jvm && test ! -e /opt/java8 && test ! -e /opt/maven &&
        test ! -e "$HOME/.m2"'
check "source-only: no .jar/.war/.ear/.class file anywhere in the image" \
    sh -c "out=\$(docker exec $name find / -xdev \\( -path /proc -o -path /sys \\) -prune -o -type f \\
               \\( -name '*.jar' -o -name '*.war' -o -name '*.ear' -o -name '*.class' \\) -print 2>&1);
           [ -z \"\$out\" ] || { echo \"\$out\" | head; false; }"
check "label r8.java.reference=none (the harness drops the run-the-original prompt)" \
    sh -c "[ \"\$(docker image inspect -f '{{index .Config.Labels \"r8.java.reference\"}}' '$IMAGE')\" = none ]"
check "AGENTS.md: the original is source only, no reference-server command" \
    ag 'grep -q "^## The original is source only" AGENTS.md && ! grep -qE "jetty:run|/opt/java8|mvn " AGENTS.md'

# -- opencode with the LiteLLM provider, no network --------------------------------
out=$(oc 'opencode debug config 2>&1; echo "rc=$?"' 2>&1)
if echo "$out" | grep -q '"litellm"' && echo "$out" | grep -q '^rc=0$' \
        && ! echo "$out" | grep -qE 'ENOTFOUND|fetch failed|EAI_AGAIN'; then
    pass "opencode debug config lists provider litellm, no fetch errors"
else
    fail "opencode debug config lists provider litellm, no fetch errors" "$out"
fi
out=$(oc '(python3 /t/mock_litellm.py 4000 /tmp/mock.log &) ; sleep 1
          timeout 300 opencode run --standalone --format json --print-logs \
              --model "litellm/test-model#high" "say hi" 2>&1; echo "rc=$?"
          echo "--- requests"; cat /tmp/mock.log' 2>&1)
if echo "$out" | grep -q '"text":"mock-ok"' && echo "$out" | grep -q '^rc=0$' \
        && echo "$out" | grep -q '"reasoning_effort":"high"' \
        && ! echo "$out" | grep -qE 'level=ERROR|ENOTFOUND|fetch failed|EAI_AGAIN|models\.dev'; then
    pass "opencode run: litellm provider loads offline, variant high sends reasoning_effort"
else
    fail "opencode run: litellm provider loads offline, variant high sends reasoning_effort" \
        "$(echo "$out" | grep -E 'level=(ERROR|WARN)|"type":"(text|error)"|rc=|Error' | cut -c1-300)"
fi

check "ripgrep on PATH (opencode's grep/glob/list tools)" \
    ag 'command -v rg && rg --version | grep -q "^ripgrep "'
# A turn whose model answer is a grep, then a glob tool call: the tools must run
# offline on the image's rg (2.2.5 otherwise downloads ripgrep from GitHub).
out=$(oc '(python3 /t/mock_litellm.py 4001 /tmp/mock-tools.log \
              "grep={\"pattern\":\"The original is source only\",\"path\":\"/work\"}" \
              "glob={\"pattern\":\"**/R8_PATCHES.md\",\"path\":\"/work\"}" &) ; sleep 1
          sed "s#127.0.0.1:4000#127.0.0.1:4001#" /t/opencode-min.json > /tmp/oc-tools.json
          OPENCODE_CONFIG=/tmp/oc-tools.json timeout 300 opencode run --standalone --format json \
              --auto --print-logs --title tools --model litellm/test-model "find things" 2>&1
          echo "rc=$?"; echo "--- tool results sent back"
          grep -v "^AUTH" /tmp/mock-tools.log | python3 -c "
import json, sys
for line in sys.stdin:
    for m in json.loads(line).get(\"messages\", []):
        if m.get(\"role\") == \"tool\": print(\"TOOL\", json.dumps(m.get(\"content\")))" | sort -u
          echo "cached rg: $(ls -A "$HOME/.cache/opencode/bin" 2>/dev/null)"' 2>&1)
if echo "$out" | grep -q '"tool":"grep","state":{"status":"completed"' \
        && echo "$out" | grep -q '"tool":"glob","state":{"status":"completed"' \
        && echo "$out" | grep '^TOOL' | grep -q 'AGENTS.md' \
        && echo "$out" | grep '^TOOL' | grep -q 'R8_PATCHES.md' \
        && echo "$out" | grep -q '"text":"mock-ok"' && echo "$out" | grep -q '^rc=0$' \
        && echo "$out" | grep -q '^cached rg: $' \
        && ! echo "$out" | grep -qiE 'downloading ripgrep|level=ERROR|ripgrep execution failed'; then
    pass "opencode grep + glob tools run offline on the image's rg (no ripgrep download)"
else
    fail "opencode grep + glob tools run offline on the image's rg (no ripgrep download)" \
        "$(echo "$out" | grep -iE 'ripgrep|level=ERROR|"type":"(tool_use|error)"|^TOOL|^rc=|^cached' | cut -c1-300)"
fi

# -- Rust from the local registry --------------------------------------------------
check "cargo new + cargo add axum + cargo build, offline" \
    ag 'rm -rf /tmp/t && cargo new -q /tmp/t && cd /tmp/t && cargo add -q axum && cargo build -q'

# -- cargo mirror switch -----------------------------------------------------------
out=$(docker run --rm --network none -e R8_CARGO_MIRROR=https://nexus.example/repository/crates/ \
          -e GATE1_PROXY_HOST=egress "$IMAGE" sh -c 'cat "$CARGO_HOME/config.toml"' 2>&1)
if echo "$out" | grep -q 'registry = "sparse+https://nexus.example/repository/crates/"' \
        && echo "$out" | grep -q 'replace-with = "r8-nexus"' && echo "$out" | grep -q 'offline = false' \
        && echo "$out" | grep -q 'proxy = "egress:8888"'; then
    pass "R8_CARGO_MIRROR rewrites the cargo config"
else
    fail "R8_CARGO_MIRROR rewrites the cargo config" "$out"
fi

if [ "$failures" = 0 ]; then echo "sandbox offline: ok"; exit 0; fi
echo "sandbox offline: FAIL ($failures checks)"; exit 1
