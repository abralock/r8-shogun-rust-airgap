"""Extract Cargo.lock + Cargo.toml (manifests only, never source) from saved r8 run records.

    python -I tools/extract_locks.py SRC/runs fixtures/cargo-locks

Writes <model_slug>-<run_id>[-r<rep>].lock and .toml per r8_shogun_rust record. If the
manifest declares a workspace with members, the members' Cargo.toml files are written
under <stem>/<member>/Cargo.toml. No other file from a record is ever written.
"""
from __future__ import annotations

import fnmatch
import json
import sys
import tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from scorers.base import parse_files  # noqa: E402

CASE_ID = "r8_shogun_rust"


def _members(toml_text: str) -> list[str]:
    try:
        ws = tomllib.loads(toml_text).get("workspace") or {}
    except tomllib.TOMLDecodeError:
        return []
    return list(ws.get("members") or [])


def extract(src_runs: Path, out_dir: Path) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for f in sorted(Path(src_runs).glob("*/agentic/*/*.json")):
        try:
            rec = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if not isinstance(rec, dict) or rec.get("case_id") != CASE_ID:
            continue
        files = parse_files(rec.get("output_text") or "")
        lock, toml = files.get("rust/Cargo.lock"), files.get("rust/Cargo.toml")
        if lock is None or toml is None:
            print(f"skip {f.name}: missing Cargo.lock or Cargo.toml", file=sys.stderr)
            continue
        stem = f"{rec['model_slug']}-{rec['run_id']}"
        if rec.get("rep"):
            stem += f"-r{rec['rep']}"
        for ext, body in (("lock", lock), ("toml", toml)):
            p = out_dir / f"{stem}.{ext}"
            p.write_text(body)
            written.append(p)
        for pat in _members(toml):
            for path, body in files.items():
                if not path.startswith("rust/") or not path.endswith("/Cargo.toml"):
                    continue
                rel = path[len("rust/"):-len("/Cargo.toml")]
                if rel and fnmatch.fnmatch(rel, pat.rstrip("/")):
                    p = out_dir / stem / rel / "Cargo.toml"
                    p.parent.mkdir(parents=True, exist_ok=True)
                    p.write_text(body)
                    written.append(p)
    return written


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("usage: extract_locks.py SRC_RUNS OUT_DIR")
    paths = extract(Path(sys.argv[1]), Path(sys.argv[2]))
    print(f"wrote {len(paths)} files")
