#!/usr/bin/env bash
# Usage: tests/image/sandbox_offline.sh IMAGE
# Checks the r8 sandbox with no network at all (docker --network none), the
# way the harness starts it: an empty /work, GATE1_POSTGRES=1, the command run
# by the entrypoint as user agent. Last line: "sandbox offline: ok".
#   - entrypoint: seeds an empty /work (and only an empty one), starts
#     PostgreSQL, runs the command as agent in /work, handles the mirror switches
#   - opencode 2.2.5 loads the LiteLLM provider (tests/image/opencode-min.json)
#     and completes a turn against a local mock of LiteLLM, with no fetch errors
#   - Java 8 only at /opt/java8, nothing on PATH; Maven offline
#   - the reference server (command taken from AGENTS.md) starts offline and
#     answers GET /rest/users as admin within REF_TIMEOUT_S (600 s)
#   - cargo new + cargo add axum + cargo build work from the local registry
set -u
IMAGE="${1:?usage: $0 IMAGE}"
here=$(cd "$(dirname "$0")" && pwd)
name="r8-sandbox-test-$$"
REF_TIMEOUT_S="${REF_TIMEOUT_S:-600}"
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

# -- reference server, started now (slow under emulation), checked at the end -------
refcmd=$(docker exec "$name" sh -c "grep -m1 '^ *JAVA_HOME=.*jetty:run' /work/AGENTS.md" 2>/dev/null \
         | sed -e 's/^ *//' -e 's/`//g')
if [ -n "$refcmd" ] && echo "$refcmd" | grep -q ' mvn -o '; then
    pass "AGENTS.md has the offline reference-server command"
    ag 'createdb ref' >/dev/null 2>&1
    docker exec -d -u agent -w /work/reference/reference-app "$name" \
        sh -c "$refcmd > /tmp/ref.log 2>&1"
    ref_started=$(date +%s)
else
    fail "AGENTS.md has the offline reference-server command" "got: '$refcmd'"
fi

# -- toolchains --------------------------------------------------------------------
check "opencode --version is opencode v2.2.5" \
    sh -c "[ \"\$(docker exec -u agent $name opencode --version)\" = 'opencode v2.2.5' ]"
check "no java on PATH, no system JDK; Java 8 at /opt/java8" \
    ag '! command -v java && ! command -v javac && test ! -e /usr/lib/jvm &&
        /opt/java8/bin/java -version 2>&1 | grep -q "version \"1\.8\."'
check "mvn 3.8 runs on JAVA_HOME=/opt/java8" \
    ag 'mvn -v | grep -q "^Apache Maven 3\.8\." && mvn -v | grep -q "Java version: 1\.8\."'
check "Maven settings.xml is offline" \
    ag 'grep -q "<offline>true</offline>" "$HOME/.m2/settings.xml" &&
        test -d "$HOME/.m2/repository/org/eclipse/jetty"'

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

# -- Rust from the local registry --------------------------------------------------
check "cargo new + cargo add axum + cargo build, offline" \
    ag 'rm -rf /tmp/t && cargo new -q /tmp/t && cd /tmp/t && cargo add -q axum && cargo build -q'

# -- mirror switches ---------------------------------------------------------------
out=$(docker run --rm --network none -e R8_CARGO_MIRROR=https://nexus.example/repository/crates/ \
          -e R8_MAVEN_MIRROR=https://nexus.example/repository/maven/ -e GATE1_PROXY_HOST=egress \
          "$IMAGE" sh -c 'cat "$CARGO_HOME/config.toml"; echo ---; cat "$HOME/.m2/settings.xml"' 2>&1)
if echo "$out" | grep -q 'registry = "sparse+https://nexus.example/repository/crates/"' \
        && echo "$out" | grep -q 'replace-with = "r8-nexus"' && echo "$out" | grep -q 'offline = false' \
        && echo "$out" | grep -q '<url>https://nexus.example/repository/maven/</url>' \
        && echo "$out" | grep -q '<mirrorOf>\*</mirrorOf>' && echo "$out" | grep -q '<offline>false</offline>' \
        && echo "$out" | grep -q '<host>egress</host>'; then
    pass "R8_CARGO_MIRROR / R8_MAVEN_MIRROR rewrite cargo and Maven config"
else
    fail "R8_CARGO_MIRROR / R8_MAVEN_MIRROR rewrite cargo and Maven config" "$out"
fi

# -- reference server result ---------------------------------------------------------
# The AGENTS.md command runs Maven with -q, which also hides Jetty's
# "Started Jetty Server" line, so readiness is the REST API answering.
if [ -n "${ref_started:-}" ]; then
    status=timeout
    while [ $(( $(date +%s) - ref_started )) -lt "$REF_TIMEOUT_S" ]; do
        code=$(ag 'curl -s -o /dev/null -w "%{http_code}" -u admin:shogun http://localhost:8081/rest/users' 2>/dev/null)
        if [ "$code" = 200 ]; then status=started; break; fi
        if docker exec "$name" grep -qE 'BUILD FAILURE|Failed startup|\[ERROR\]' /tmp/ref.log 2>/dev/null; then
            status=failed; break
        fi
        sleep 5
    done
    took=$(( $(date +%s) - ref_started ))
    if [ "$status" = started ]; then
        pass "reference server (AGENTS.md command) up offline in ${took}s: GET /rest/users as admin -> 200"
    else
        fail "reference server (AGENTS.md command) up within ${REF_TIMEOUT_S}s ($status after ${took}s)" \
            "$(docker exec "$name" sh -c 'grep -E "ERROR|Caused by|Could not|offline" /tmp/ref.log | head -20; tail -5 /tmp/ref.log' 2>&1)"
    fi
fi

if [ "$failures" = 0 ]; then echo "sandbox offline: ok"; exit 0; fi
echo "sandbox offline: FAIL ($failures checks)"; exit 1
