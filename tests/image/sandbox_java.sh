#!/usr/bin/env bash
# Usage: tests/image/sandbox_java.sh IMAGE
# Checks r8-sandbox-java (v1.3.0+: the modernised original) with no network at
# all (docker --network none), started the way the harness starts it.
# Last line: "sandbox java: ok".
#   - label r8.java.reference=modern; Java 21 only under /opt/java21 (not on
#     PATH); Maven 3.9.16; the modernised shogun-core jar in the local
#     repository; no log4j 1.x or H2
#   - /work/reference is the ORIGINAL source (what the agent ports), unchanged
#   - the original runs offline with the exact command the task prompt gives
#     the agent (r8-reference-app), and answers: 401 without a login, 200 + the
#     demo users with one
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

check "label r8.java.reference=modern" \
    sh -c "[ \"\$(docker image inspect -f '{{index .Config.Labels \"r8.java.reference\"}}' '$IMAGE')\" = modern ]"

if ! docker run -d --name "$name" --network none -e GATE1_POSTGRES=1 "$IMAGE" \
        sh -c 'touch /tmp/entry-done; exec sleep infinity' >/dev/null; then
    echo "sandbox java: FAIL (container did not start)"; exit 1
fi
for _ in $(seq 1 120); do
    docker exec "$name" test -e /tmp/entry-done 2>/dev/null && break
    sleep 1
done

check "Java 21 in /opt/java21 only, Maven 3.9.16" \
    ag '! command -v java && ! command -v javac &&
        /opt/java21/bin/java -version 2>&1 | grep -q "version \"21\." &&
        mvn -v | grep -q "^Apache Maven 3\.9\.16" && command -v r8-reference-app'
check "modernised shogun-core in the local Maven repository; no log4j 1.x, no H2" \
    ag 'test -f ~/.m2/repository/de/terrestris/shogun-core-main/5.3.14-r8modern/shogun-core-main-5.3.14-r8modern.jar &&
        test ! -e ~/.m2/repository/log4j/log4j && test ! -e ~/.m2/repository/com/h2database'
check "/work/reference is the original source (Java 8 pom, javax, Hibernate Criteria)" \
    ag 'grep -q "<jdk.version>1.8</jdk.version>" reference/reference-app/pom.xml &&
        grep -rq "^import javax.persistence" reference/shogun-core/shogun-core-main/src/main/java &&
        grep -rq "org.hibernate.criterion" reference/shogun-core/shogun-core-main/src/main/java &&
        ! grep -rq "r8 modernisation" reference'

# The command from the task prompt, as the agent would run it.
ag 'createdb ref &&
    (R8_JDBC_URL=jdbc:postgresql://localhost:5432/ref nohup r8-reference-app > /tmp/jetty.log 2>&1 &)' >/dev/null 2>&1
code=000
for _ in $(seq 1 150); do
    code=$(ag 'curl -s -o /dev/null -w "%{http_code}" -u admin:shogun http://localhost:8081/rest/users' 2>/dev/null)
    [ "$code" = 200 ] && break
    ag 'pgrep -f jetty:run >/dev/null' || break
    sleep 4
done
if [ "$code" = 200 ]; then
    pass "the original starts offline with the prompt's command (r8-reference-app)"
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
