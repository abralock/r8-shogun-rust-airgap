#!/usr/bin/env bash
# crate_coverage.sh IMAGE -- prove the offline registry covers every saved port + helpers.
# IMAGE must be a rust image with the r8-crates registry/config installed. Runs --network none.
set -uo pipefail
IMAGE="${1:?usage: crate_coverage.sh IMAGE}"
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
LOCKS="$ROOT/fixtures/cargo-locks"

shopt -s nullglob
ports=("$LOCKS"/*.lock)
total=$(( ${#ports[@]} + 1 ))
ok=0

# Runs a script inside IMAGE with no network; fixtures + helpers mounted read-only.
run() {
  docker run --rm --network none --platform linux/amd64 \
    -v "$LOCKS:/locks:ro" -v "$ROOT/crates/helpers:/helpers:ro" \
    "$IMAGE" bash -c "$1"
}

# Per-port: project from saved .toml + .lock + stub sources, then cargo fetch --locked --offline.
# Full release build only for the Opus 5.5 port.
for lock in "${ports[@]}"; do
  stem="$(basename "$lock" .lock)"
  full=0; [[ "$stem" == claude-opus-5-5-* ]] && full=1
  echo "== $stem (full build: $full)"
  if run '
    set -e
    stem="'"$stem"'"; full='"$full"'
    mkdir -p /work/p/src && cd /work/p
    cp /locks/$stem.toml Cargo.toml && cp /locks/$stem.lock Cargo.lock
    echo "fn main(){}" > src/main.rs; : > src/lib.rs
    # create any other target paths the manifest names
    for p in $(grep -oE "path *= *\"[^\"]+\"" Cargo.toml | sed -E "s/.*\"(.*)\"/\1/"); do
      mkdir -p "$(dirname "$p")"; [ -e "$p" ] || { case "$p" in *main.rs) echo "fn main(){}" > "$p";; *) : > "$p";; esac; }
    done
    cargo fetch --locked --offline
    if [ "$full" = 1 ]; then cargo build --release --locked --offline; fi
  '; then ok=$((ok+1)); else echo "FAIL: $stem"; fi
done

echo "== helpers"
if run '
  set -e
  mkdir -p /work/h && cp -r /helpers/. /work/h/ && cd /work/h
  cargo fetch --locked --offline
'; then ok=$((ok+1)); else echo "FAIL: crates/helpers"; fi

echo "== cargo add axum sqlx + build"
if ! run '
  set -e
  mkdir -p /work && cd /work && cargo new t >/dev/null 2>&1 && cd t
  cargo add axum sqlx --features sqlx/postgres
  cargo build --offline
'; then echo "FAIL: cargo new t / add axum sqlx"; echo "crate coverage: FAILED ($ok/$total ports ok, add/build check failed)"; exit 1; fi

echo "crate coverage: $ok/$total ok"
[ "$ok" -eq "$total" ]
