#!/usr/bin/env bash
# egress.sh IMAGE -- prove the r8-egress proxy allows only R8_ALLOW_HOSTS (any port, CONNECT + plain HTTP).
set -uo pipefail
IMAGE="${1:?usage: egress.sh IMAGE}"
SFX="$$"
NET_INT="r8egt-int-$SFX"; NET_EXT="r8egt-ext-$SFX"
PROXY="r8egt-proxy-$SFX"; BACKEND="r8egt-back-$SFX"
CURL_IMG="curlimages/curl:8.10.1"
fail=0
cleanup() {
  docker rm -f "$PROXY" "$BACKEND" >/dev/null 2>&1
  docker network rm "$NET_INT" "$NET_EXT" >/dev/null 2>&1
}
trap cleanup EXIT
check() { # name expected actual
  if [ "$2" = "$3" ]; then echo "PASS: $1 ($3)"; else echo "FAIL: $1 (expected $2, got $3)"; fail=1; fi
}

# Empty env -> exit 64 with message.
out="$(docker run --rm --platform linux/amd64 -e R8_ALLOW_HOSTS= "$IMAGE" 2>&1)"; rc=$?
check "empty R8_ALLOW_HOSTS exits 64" 64 "$rc"
case "$out" in *"R8_ALLOW_HOSTS is empty"*) check "empty message" ok ok;; *) check "empty message" ok "missing: $out";; esac
out="$(docker run --rm --platform linux/amd64 -e 'R8_ALLOW_HOSTS= , ,' "$IMAGE" 2>&1)"; rc=$?
check "blank-only R8_ALLOW_HOSTS exits 64" 64 "$rc"

docker network create --internal "$NET_INT" >/dev/null
docker network create "$NET_EXT" >/dev/null

# Backend: plain http server on a non-default port (8000), on the internal net.
docker run -d --name "$BACKEND" --network "$NET_INT" --network-alias backend.test --entrypoint sh \
  python:3.12-alpine -c 'mkdir /w && echo hello-backend > /w/index.html && cd /w && exec python -m http.server 4000' >/dev/null

# Proxy: example.com plus backend.test:4000 (port suffix + whitespace must be stripped).
docker run -d --name "$PROXY" --platform linux/amd64 --network "$NET_INT" --network-alias egress \
  -e 'R8_ALLOW_HOSTS= example.com , backend.test:4000 ' "$IMAGE" >/dev/null
docker network connect "$NET_EXT" "$PROXY"
sleep 3

cc() { docker run --rm --network "$NET_INT" "$CURL_IMG" -s -o /dev/null -w '%{http_code}' --max-time 20 "$@" 2>/dev/null; }
cc_body() { docker run --rm --network "$NET_INT" "$CURL_IMG" -s --max-time 20 "$@" 2>/dev/null; }
P="http://egress:8888"

check "https://example.com via proxy" 200 "$(cc -x $P https://example.com)"
check "http://example.com via proxy (plain)" 200 "$(cc -x $P http://example.com)"
check "https://github.com refused" 000 "$(cc -x $P https://github.com)"
check "http://github.com refused" 403 "$(cc -x $P http://github.com)"
check "lookalike notexample.com refused" 403 "$(cc -x $P http://notexample.com)"
check "lookalike example.com.evil.io refused" 403 "$(cc -x $P http://example.com.evil.io)"
check "plain http to allowed host on port 4000" hello-backend "$(cc_body -x $P http://backend.test:4000/index.html | tr -d '\n')"
check "CONNECT tunnel to allowed host on port 4000" hello-backend "$(cc_body -p -x $P http://backend.test:4000/index.html | tr -d '\n')"
check "sandbox has no direct route" 000 "$(cc https://example.com)"

logs="$(docker logs "$PROXY" 2>&1)"
echo "$logs" | grep -Eq 'Established connection to host "example.com"' && check "log OK regex" ok ok || check "log OK regex" ok missing
echo "$logs" | grep -Eq 'refused on filtered \w+ "github.com"' && check "log refused regex" ok ok || check "log refused regex" ok missing

[ "$fail" = 0 ] && echo "egress: ALL PASS" || echo "egress: FAILED"
exit "$fail"
