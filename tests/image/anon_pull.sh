#!/usr/bin/env bash
# Usage: tests/image/anon_pull.sh [REGISTRY_PREFIX]
# Pulls every published r8 image with no credentials at all (an empty
# DOCKER_CONFIG), as the corporate VM will, and checks each is linux/amd64.
# Prints one line per image with its architecture and digest. A failed pull
# usually means the package is still private: the line names it, and the
# owner makes it public (github.com/users/abralock/packages/container/<name>/settings).
# Last line: "anon pull: ok (7/7)".
set -u
PREFIX="${1:-ghcr.io/abralock}"
IMAGES="r8-crates:v1.0.0 r8-sandbox:v1.0.0 r8-scorer-rust:v1.0.0 r8-tests:v1.0.0
        r8-egress:v1.0.0 r8-runner:v1.0.0 r8-postgres:17-alpine"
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
