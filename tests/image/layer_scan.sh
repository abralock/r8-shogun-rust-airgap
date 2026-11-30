#!/usr/bin/env bash
# Usage: tests/image/layer_scan.sh IMAGE CONTROL_STRING
# Scans every layer of IMAGE for the plaintext hidden tests:
#   - `docker save` (fails loudly if it fails) into a directory;
#   - every blob decompressed by its magic bytes (gzip, zstd, or plain), so it
#     works with both the classic and the containerd image store;
#   - tar member names: no r8_hidden_tests/, scenarios.py, goldens.json,
#     seed.sql, reference_check.json, or runner.py outside Python's stdlib;
#   - contents: none of MARKERS, short identifiers that occur only in the
#     plaintext tests (runner.py, scenarios.py, goldens.json, seed.sql). They
#     are code names and a comment, not test answers;
#   - positive control: CONTROL_STRING (a string the image does contain, e.g.
#     "R8_TESTS_KEY missing") must be found at least once, so the scan fails
#     instead of passing quietly if it ever cannot read the layers.
# Last line: "layer scan: ok".
set -euo pipefail
IMAGE="${1:?usage: $0 IMAGE CONTROL_STRING}"
CONTROL="${2:?usage: $0 IMAGE CONTROL_STRING}"
MARKERS=('NEW_ID_FLOOR' 'def run_scenario' 'TABLES_OF = {' '"new#1"' 'the data every scenario starts from')
BAD_NAME='(^|/)(r8_hidden_tests(/|$)|scenarios\.py$|goldens\.json$|seed\.sql$|reference_check\.json$)'
STDLIB_RUNNER='(^|/)usr/local/lib/python3\.[0-9]+/unittest/runner\.py$'

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
if ! docker save --platform linux/amd64 -o "$tmp/image.tar" "$IMAGE" 2>"$tmp/err"; then
  docker save -o "$tmp/image.tar" "$IMAGE" \
    || { echo "layer scan: docker save $IMAGE failed: $(cat "$tmp/err")"; exit 1; }
fi
mkdir "$tmp/x"
tar -xf "$tmp/image.tar" -C "$tmp/x"
rm "$tmp/image.tar"

blobs=0; gz=0; zst=0; plain=0; tars=0; members=0; control=0; failures=0
declare -a hits=()
for m in "${MARKERS[@]}"; do hits+=(0); done
names_found=""
while IFS= read -r -d '' f; do
  blobs=$((blobs + 1))
  rm -f "$tmp/blob"
  magic=$(od -An -tx1 -N4 "$f" | tr -d ' \n')
  case "$magic" in
    1f8b*)    gz=$((gz + 1));     gzip -dc "$f" > "$tmp/blob" ;;
    28b52ffd) zst=$((zst + 1));   zstd -qdc "$f" > "$tmp/blob" ;;
    *)        plain=$((plain + 1)); cat "$f" > "$tmp/blob" ;;
  esac
  if tar -tf "$tmp/blob" > "$tmp/names" 2>/dev/null && [ -s "$tmp/names" ]; then
    tars=$((tars + 1))
    members=$((members + $(wc -l < "$tmp/names")))
    bad=$(grep -E "$BAD_NAME" "$tmp/names" || true)
    bad+=$(grep -E '(^|/)runner\.py$' "$tmp/names" | grep -Ev "$STDLIB_RUNNER" || true)
    [ -n "$bad" ] && names_found+="$bad"$'\n'
  fi
  control=$((control + $(grep -a -c -F -- "$CONTROL" "$tmp/blob" || true)))
  for i in "${!MARKERS[@]}"; do
    hits[$i]=$((hits[$i] + $(grep -a -c -F -- "${MARKERS[$i]}" "$tmp/blob" || true)))
  done
done < <(find "$tmp/x" -type f -print0)

echo "layer scan: $IMAGE: $blobs blobs (gzip $gz, zstd $zst, plain $plain), $tars tar layers, $members members"
if [ "$tars" -gt 0 ] && [ "$control" -ge 1 ]; then
  echo "ok   positive control '$CONTROL': $control hit(s)"
else
  echo "FAIL positive control '$CONTROL': $control hit(s) in $tars tar layers: the scan cannot read the layers"
  failures=$((failures + 1))
fi
for i in "${!MARKERS[@]}"; do
  if [ "${hits[$i]}" = 0 ]; then echo "ok   marker '${MARKERS[$i]}': 0 hits"
  else echo "FAIL marker '${MARKERS[$i]}': ${hits[$i]} hit(s)"; failures=$((failures + 1)); fi
done
if [ -z "$names_found" ]; then echo "ok   no hidden-test file names in any layer"
else echo "FAIL hidden-test file names in the layers:"; printf '%s' "$names_found" | sed 's/^/     /'
     failures=$((failures + 1)); fi
if [ "$failures" = 0 ]; then echo "layer scan: ok"; else echo "layer scan: FAIL ($failures)"; exit 1; fi
