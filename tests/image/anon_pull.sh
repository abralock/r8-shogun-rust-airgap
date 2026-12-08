#!/usr/bin/env bash
# Usage: tests/image/anon_pull.sh [TAG] [PG_TAG] [TESTS_TAG]
#   TAG:       tag of crates, sandbox, sandbox-java (after v1.1.0), scorer-rust, egress, runner (default v1.3.0)
#   PG_TAG:    tag of r8-postgres (default 17-alpine-TAG)
#   TESTS_TAG: tag of r8-tests (default TAG)
# Pulls every published r8 image with no credentials at all (an empty
# DOCKER_CONFIG), as the corporate VM will, and checks each is linux/amd64.
# Prints one line per image with its architecture and digest. A failed pull
# usually means the package is still private: the line names it, and the
# owner makes it public (github.com/users/abralock/packages/container/<name>/settings).
# Last line: "anon pull: ok (8/8)" (7/7 for v1.1.0 and older).
set -u
TAG="${1:-v1.3.0}"
PG_TAG="${2:-17-alpine-$TAG}"
TESTS_TAG="${3:-$TAG}"
PREFIX="${R8_REGISTRY:-ghcr.io/abralock}"
IMAGES="r8-crates:$TAG r8-sandbox:$TAG r8-scorer-rust:$TAG r8-tests:$TESTS_TAG
        r8-egress:$TAG r8-runner:$TAG r8-postgres:$PG_TAG"
case "$TAG" in v1.0.*|v1.1.0) ;; *) IMAGES="$IMAGES r8-sandbox-java:$TAG" ;; esac   # new after v1.1.0
DOCKER_CONFIG=$(mktemp -d)                # no login, no credential helper
export DOCKER_CONFIG
trap 'rm -rf "$DOCKER_CONFIG"' EXIT
echo '{}' > "$DOCKER_CONFIG/config.json"

ok=0; total=0; bad=()
for name in $IMAGES; do
  total=$((total + 1))
  ref="$PREFIX/$name"
  docker image rm -f "$ref" >/dev/null 2>&1 || true      # pull from the registry, not a cache
  if ! out=$(docker pull --platform linux/amd64 "$ref" 2>&1); then
    echo "FAIL $ref: anonymous pull failed (package private or missing): $(tail -n1 <<<"$out")"
    bad+=("${name%%:*}")
    continue
  fi
  arch=$(docker image inspect -f '{{.Os}}/{{.Architecture}}' "$ref")
  digest=$(docker image inspect -f '{{range .RepoDigests}}{{.}} {{end}}' "$ref" | tr ' ' '\n' \
           | grep -m1 "^$PREFIX/${name%%:*}@" || true)
  if [ "$arch" = linux/amd64 ]; then
    echo "ok   $ref  $arch  ${digest#*@}"
    ok=$((ok + 1))
  else
    echo "FAIL $ref: architecture $arch, want linux/amd64"
    bad+=("${name%%:*}")
  fi
done
if [ "$ok" = "$total" ]; then echo "anon pull: ok ($ok/$total)"; exit 0; fi
echo "anon pull: FAIL ($ok/$total) — not anonymously pullable as linux/amd64: ${bad[*]}"
exit 1
