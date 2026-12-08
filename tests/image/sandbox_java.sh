#!/usr/bin/env bash
# Usage: tests/image/sandbox_java.sh IMAGE
# Checks r8-sandbox-java ("option A") with no network at all (docker --network
# none), started the way the harness starts it. Last line: "sandbox java: ok".
#   - label r8.java.reference=patched; Java 8 only under /opt/java8 (not on
#     PATH); Maven 3.9.16; no log4j 1.x or H2 in the local repository
#   - the seeded reference app has the option A pom and its R8_PATCHES note
#   - the original runs offline with the exact command the task prompt gives
#     the agent, and answers: 401 without a login, 200 + the demo users with one
# The 490 hidden tests need the key, so they are not run here (see
# docs/sandbox-java.md for the local run that checks all of them).
set -u
IMAGE="${1:?usage: $0 IMAGE}"
name="r8-sandbox-java-test-$$"
failures=0
cleanup() { docker rm -f "$name" >/dev/null 2>&1 || true; }
trap cleanup EXIT
pass() { echo "ok   $1"; }
fail() { echo "FAIL $1"; [ -n "${2:-}" ] && printf '%s\n' "$2" | tail -n 25 | sed 's/^/     /'
         failures=$((failures + 1)); }
check() { local label=$1 out; shift
          if out=$("$@" 2>&1); then pass "$label"; else fail "$label" "$out"; fi; }
ag() { docker exec -u agent -w /work "$name" sh -c "$1"; }

check "label r8.java.reference=patched" \
    sh -c "[ \"\$(docker image inspect -f '{{index .Config.Labels \"r8.java.reference\"}}' '$IMAGE')\" = patched ]"

if ! docker run -d --name "$name" --network none -e GATE1_POSTGRES=1 "$IMAGE" \
        sh -c 'touch /tmp/entry-done; exec sleep infinity' >/dev/null; then
    echo "sandbox java: FAIL (container did not start)"; exit 1
fi
for _ in $(seq 1 120); do
    docker exec "$name" test -e /tmp/entry-done 2>/dev/null && break
    sleep 1
done

check "Java 8 in /opt/java8 only, Maven 3.9.16" \
    ag '! command -v java && ! command -v javac &&
        /opt/java8/bin/java -version 2>&1 | grep -q "version \"1\.8\." &&
        mvn -v | grep -q "^Apache Maven 3\.9\.16"'
check "no log4j 1.x and no H2 in the local Maven repository" \
    ag 'test -d ~/.m2/repository/de/terrestris/shogun-core-main &&
        test ! -e ~/.m2/repository/log4j/log4j && test ! -e ~/.m2/repository/com/h2database'
check "seeded reference app: option A pom and its R8_PATCHES note" \
    ag 'grep -q "<artifactId>reload4j</artifactId>" reference/reference-app/pom.xml &&
        grep -q "r8-sandbox-java" reference/reference-app/R8_PATCHES.md'

# The command from the task prompt, as the agent would run it.
ag 'createdb ref && cd reference/reference-app &&
    (JAVA_HOME=/opt/java8 R8_JDBC_URL=jdbc:postgresql://localhost:5432/ref \
     nohup mvn -q -DskipTests jetty:run > /tmp/jetty.log 2>&1 &)' >/dev/null 2>&1
code=000
for _ in $(seq 1 150); do
    code=$(ag 'curl -s -o /dev/null -w "%{http_code}" -u admin:shogun http://localhost:8081/rest/users' 2>/dev/null)
    [ "$code" = 200 ] && break
    ag 'pgrep -f jetty:run >/dev/null' || break
    sleep 4
done
if [ "$code" = 200 ]; then
    pass "the original starts offline with the prompt's command (mvn -q -DskipTests jetty:run)"
else
    fail "the original starts offline with the prompt's command (last HTTP $code)" \
         "$(docker exec "$name" sh -c 'grep -E "ERROR|Exception|Caused by" /tmp/jetty.log | head -20; tail -15 /tmp/jetty.log')"
fi
check "GET /rest/users with admin/shogun lists the demo users" \
    sh -c "docker exec -u agent $name curl -sf -u admin:shogun http://localhost:8081/rest/users | grep -Eq '\"accountName\": *\"admin\"'"
check "GET /rest/users without a login is refused (401)" \
    sh -c "[ \"\$(docker exec -u agent $name curl -s -o /dev/null -w '%{http_code}' http://localhost:8081/rest/users)\" = 401 ]"

if [ "$failures" = 0 ]; then echo "sandbox java: ok"; exit 0; fi
echo "sandbox java: FAIL ($failures)"; exit 1
