#!/bin/bash
# Decrypt the hidden tests into RAM (/dev/shm vanishes with the container), then run runner.py with the given args.
#   --list  print the number of scored scenarios
#   --seed  print seed.sql (so the host can pre-seed the database)
set -u
if [ -z "${R8_TESTS_KEY:-}" ]; then
  echo "R8_TESTS_KEY missing" >&2
  exit 64
fi
WORK=/dev/shm/tests
rm -rf "$WORK"; mkdir -p "$WORK"; chmod 700 "$WORK"
if ! age -d -i <(printf '%s\n' "$R8_TESTS_KEY") /opt/r8/hidden.tar.age 2>/dev/null | tar -x -C "$WORK" 2>/dev/null \
   || [ ! -f "$WORK/r8_hidden_tests/runner.py" ]; then
  echo "R8_TESTS_KEY cannot decrypt the hidden tests" >&2
  exit 65
fi
cd "$WORK/r8_hidden_tests" || exit 65
case "${1:-}" in
  --list)
    exec python -B -c 'import json, scenarios; g = json.load(open("goldens.json")); print(sum(1 for s in scenarios.SCENARIOS if s["id"] in g))' ;;
  --seed)
    exec cat seed.sql ;;
esac
export PYTHONDONTWRITEBYTECODE=1
exec python runner.py "$@"
