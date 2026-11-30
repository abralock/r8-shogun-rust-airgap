#!/usr/bin/env bash
# Usage: tests/image/hidden_fs_check.sh IMAGE
# Fails if IMAGE's filesystem holds any file or directory named like the
# plaintext hidden tests (r8_hidden_tests/, scenarios.py, goldens.json,
# seed.sql, reference_check.json, runner.py). Prints the paths found; prints
# nothing and exits 0 when there are none.
# One path is allowed: Python's own standard library ships
# /usr/local/lib/python3.X/unittest/runner.py (python:3.12-slim, the base of
# r8-tests and r8-runner). It is not ours and holds no test data.
set -euo pipefail
IMAGE="${1:?usage: $0 IMAGE}"
found=$(docker run --rm --platform linux/amd64 --network none --entrypoint sh "$IMAGE" -c \
  'find / -xdev \( -name r8_hidden_tests -o -name scenarios.py -o -name goldens.json \
     -o -name seed.sql -o -name reference_check.json -o -name runner.py \) -print 2>/dev/null; echo "find-done"')
# the marker line proves the container ran and find finished
grep -qx 'find-done' <<<"$found" || { echo "hidden fs check: could not run find in $IMAGE" >&2; exit 1; }
hits=$(grep -vx 'find-done' <<<"$found" \
       | grep -Ev '^/usr/local/lib/python3\.[0-9]+/unittest/runner\.py$' || true)
if [ -n "$hits" ]; then
  printf '%s\n' "$hits"
  exit 1
fi
