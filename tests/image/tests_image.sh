#!/usr/bin/env bash
# Usage: [KEY_FILE=path] tests/image/tests_image.sh IMAGE
set -u
IMG="${1:?usage: tests_image.sh IMAGE}"
fail=0
ok()  { echo "PASS: $1"; }
bad() { echo "FAIL: $1"; fail=1; }

err=$(docker run --rm "$IMG" --help 2>&1 >/dev/null); rc=$?
if [ "$rc" = 64 ] && grep -q 'R8_TESTS_KEY missing' <<<"$err"; then ok "no key -> 64"; else bad "no key -> 64 (rc=$rc)"; fi

wrong=$(age-keygen 2>/dev/null | grep '^AGE-SECRET''-KEY-')
docker run --rm -e R8_TESTS_KEY="$wrong" "$IMG" --help >/dev/null 2>&1; rc=$?
if [ "$rc" = 65 ]; then ok "wrong key -> 65"; else bad "wrong key -> 65 (rc=$rc)"; fi

saved=$(mktemp); trap 'rm -f "$saved"' EXIT
docker save "$IMG" > "$saved"
n1=$(tar -xOf "$saved" | grep -a -c 'def scenario'); n2=$(tar -xOf "$saved" | grep -a -c '"category"')
if [ "$n1" = 0 ]; then ok "no 'def scenario' in layers"; else bad "'def scenario' count=$n1"; fi
if [ "$n2" = 0 ]; then ok "no '\"category\"' in layers"; else bad "'\"category\"' count=$n2"; fi

if [ -n "${KEY_FILE:-}" ]; then
  out=$(docker run --rm -e R8_TESTS_KEY="$(cat "$KEY_FILE")" "$IMG" --list 2>/dev/null)
  if [ "$out" = 490 ]; then ok "--list prints 490"; else bad "--list printed '$out'"; fi
fi
exit $fail
