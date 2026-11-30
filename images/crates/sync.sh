#!/bin/sh
# Sync every saved-port lock (+ helpers) into one local registry. Each lock needs its
# manifest beside it as Cargo.toml, so build a stub project per lock (manifest + lock +
# empty targets); cargo-local-registry only reads the lock/manifest, never compiles.
set -eu
out=/registry
mkdir -p "$out"
sync_project() {  # dir
  cargo local-registry --sync "$1/Cargo.lock" --no-delete "$out"
}
for lock in /fixtures/*.lock; do
  stem=$(basename "$lock" .lock)
  d=/work/$stem
  mkdir -p "$d/src"
  cp "$lock" "$d/Cargo.lock"; cp "/fixtures/$stem.toml" "$d/Cargo.toml"
  echo 'fn main(){}' > "$d/src/main.rs"; : > "$d/src/lib.rs"
  for p in $(grep -oE 'path *= *"[^"]+"' "$d/Cargo.toml" | sed -E 's/.*"(.*)"/\1/'); do
    mkdir -p "$d/$(dirname "$p")"; [ -e "$d/$p" ] || : > "$d/$p"
  done
  echo "sync $stem"; sync_project "$d"
done
echo "sync helpers"; sync_project /helpers
ls "$out"/*.crate | wc -l
