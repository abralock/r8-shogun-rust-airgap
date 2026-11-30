import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

LOCK = 'version = 4\n\n[[package]]\nname = "demo"\nversion = "0.1.0"\n'
TOML = '[package]\nname = "demo"\nversion = "0.1.0"\n\n[dependencies]\nserde = "1"\n'
WS_TOML = '[workspace]\nmembers = ["crates/a"]\n'
MEMBER = '[package]\nname = "a"\nversion = "0.1.0"\n'
SECRET = "fn secret_solution() {}"


def _output(toml=TOML, extra=""):
    return (
        "### FILE: rust/Cargo.lock\n```\n" + LOCK + "```\n\n"
        "### FILE: rust/Cargo.toml\n```\n" + toml + "```\n\n"
        "### FILE: rust/src/main.rs\n```rust\n" + SECRET + "\n```\n" + extra
    )


def _write(runs, name, rec):
    d = runs / "pair" / "agentic" / "run"
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_text(json.dumps(rec))


def test_extract_writes_lock_and_toml_only(tmp_path):
    from extract_locks import extract
    runs, out = tmp_path / "runs", tmp_path / "out"
    _write(runs, "m.r8_shogun_rust.R1.json",
           {"case_id": "r8_shogun_rust", "model_slug": "m", "run_id": "R1", "rep": 0,
            "output_text": _output()})
    _write(runs, "m.r8_shogun_rust.R1.r1.json",
           {"case_id": "r8_shogun_rust", "model_slug": "m", "run_id": "R1", "rep": 1,
            "output_text": _output()})
    _write(runs, "m.other.R1.json",
           {"case_id": "other", "model_slug": "m", "run_id": "R2", "rep": 0,
            "output_text": _output()})
    written = extract(runs, out)
    names = sorted(p.name for p in out.rglob("*") if p.is_file())
    assert names == ["m-R1-r1.lock", "m-R1-r1.toml", "m-R1.lock", "m-R1.toml"]
    assert sorted(p.name for p in written) == names
    assert (out / "m-R1.lock").read_text().strip() == LOCK.strip()
    assert (out / "m-R1.toml").read_text().strip() == TOML.strip()
    for p in out.rglob("*"):
        if p.is_file():
            assert SECRET not in p.read_text()
            assert p.suffix != ".rs"


def test_extract_workspace_member_manifests(tmp_path):
    from extract_locks import extract
    runs, out = tmp_path / "runs", tmp_path / "out"
    text = _output(WS_TOML, "### FILE: rust/crates/a/Cargo.toml\n```\n" + MEMBER + "```\n")
    _write(runs, "m.r8_shogun_rust.R1.json",
           {"case_id": "r8_shogun_rust", "model_slug": "m", "run_id": "R1", "rep": 0,
            "output_text": text})
    extract(runs, out)
    assert (out / "m-R1" / "crates/a/Cargo.toml").read_text().strip() == MEMBER.strip()
    assert not list(out.rglob("*.rs"))
