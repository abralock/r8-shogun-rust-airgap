#!/usr/bin/env bash
# Encrypt the hidden tests straight from SRC into fixtures/r8_hidden_tests.tar.age.
# Plaintext never touches REPO. The age identity lives only in ~/.config/r8-airgap/tests.key.
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd -P)"
SRC="${R8_SRC:-/Users/abrahamlock/Developer/Code/cicd/airgaped-cooperate/ai-model-lifecycle/ai-model-lifecycle}"
KEY="$HOME/.config/r8-airgap/tests.key"
OUT="${1:-$REPO/fixtures/r8_hidden_tests.tar.age}"

outdir="$(cd "$(dirname "$OUT")" 2>/dev/null && pwd -P)" || { echo "output dir missing" >&2; exit 1; }
case "$outdir/" in
  "$REPO"/*) ;;
  *) echo "refusing: output path is outside $REPO" >&2; exit 1 ;;
esac

if [ ! -f "$KEY" ]; then
  mkdir -p "$(dirname "$KEY")"
  (umask 077; age-keygen -o "$KEY" 2>/dev/null)
  chmod 600 "$KEY"
fi
PUB="$(age-keygen -y "$KEY")"
echo "public key: $PUB"

tar -C "$SRC/scorers/fixtures" -cf - r8_hidden_tests | age -a -r "$PUB" > "$outdir/$(basename "$OUT")"
echo "wrote $outdir/$(basename "$OUT")"
