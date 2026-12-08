#!/usr/bin/env bash
# Usage: [R8_RUST_IMAGE=..] [R8_PG_IMAGE=..] tests/image/scorer_selftest.sh
# Runs the scorer selftest with only pulled/local images. Last line: "selftest: ok".
set -u
cd "$(dirname "$0")/../.."
export R8_RUST_IMAGE="${R8_RUST_IMAGE:-ghcr.io/abralock/r8-scorer-rust:v1.2.0}"
export R8_PG_IMAGE="${R8_PG_IMAGE:-ghcr.io/abralock/r8-postgres:17-alpine-v1.2.0}"
PY="${PYTHON:-python3}"
out=$("$PY" -m scorers.r8_scorer --selftest 2>&1); rc=$?
echo "$out"
[ "$rc" = 0 ] && [ "$(tail -n1 <<<"$out")" = "selftest: ok" ]
