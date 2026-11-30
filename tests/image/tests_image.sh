#!/usr/bin/env bash
# Usage: [KEY_FILE=path] tests/image/tests_image.sh IMAGE
# Checks r8-tests without the key:
#   - no key -> exit 64 "R8_TESTS_KEY missing"; a wrong key -> exit 65
#   - no plaintext hidden tests anywhere in the image:
#       filesystem: hidden_fs_check.sh finds nothing, and /opt/r8 holds exactly
#                   entrypoint.sh and hidden.tar.age (what the Dockerfile copies)
#       layers:     layer_scan.sh decompresses every blob and finds no
#                   hidden-test file names or markers, while finding the
#                   positive control "R8_TESTS_KEY missing" (entrypoint.sh)
#   - with KEY_FILE: --list prints 490
set -euo pipefail
IMG="${1:?usage: tests_image.sh IMAGE}"
here=$(cd "$(dirname "$0")" && pwd)
fail=0
ok()  { echo "PASS: $1"; }
bad() { echo "FAIL: $1"; fail=1; }

rc=0; err=$(docker run --rm --platform linux/amd64 "$IMG" --help 2>&1 >/dev/null) || rc=$?
if [ "$rc" = 64 ] && grep -q 'R8_TESTS_KEY missing' <<<"$err"; then ok "no key -> 64"; else bad "no key -> 64 (rc=$rc)"; fi

wrong=$(age-keygen 2>/dev/null | grep '^AGE-SECRET''-KEY-')
[ -n "$wrong" ] || { echo "FAIL: age-keygen produced no key"; exit 1; }
rc=0; docker run --rm --platform linux/amd64 -e R8_TESTS_KEY="$wrong" "$IMG" --help >/dev/null 2>&1 || rc=$?
if [ "$rc" = 65 ]; then ok "wrong key -> 65"; else bad "wrong key -> 65 (rc=$rc)"; fi

rc=0; found=$("$here/hidden_fs_check.sh" "$IMG" 2>&1) || rc=$?
if [ "$rc" = 0 ] && [ -z "$found" ]; then ok "no hidden-test files in the filesystem (find printed nothing)"
else bad "hidden-test files in the filesystem (rc=$rc): $found"; fi

listing=$(docker run --rm --platform linux/amd64 --network none --entrypoint sh "$IMG" -c 'ls -A /opt/r8' | tr '\n' ' ')
if [ "$listing" = "entrypoint.sh hidden.tar.age " ]; then ok "/opt/r8 = entrypoint.sh hidden.tar.age"
else bad "/opt/r8 holds: $listing"; fi

rc=0; "$here/layer_scan.sh" "$IMG" "R8_TESTS_KEY missing" || rc=$?
if [ "$rc" = 0 ]; then ok "layer scan: no plaintext, positive control found"; else bad "layer scan (rc=$rc)"; fi

if [ -n "${KEY_FILE:-}" ]; then
  # the key by name (from this command's environment), never on a command line
  out=$(R8_TESTS_KEY="$(cat "$KEY_FILE")" docker run --rm --platform linux/amd64 -e R8_TESTS_KEY "$IMG" --list 2>/dev/null || true)
  if [ "$out" = 490 ]; then ok "--list prints 490"; else bad "--list printed '$out'"; fi
fi
exit $fail
