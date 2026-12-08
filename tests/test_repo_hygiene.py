import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def git_ls_files():
    out = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard"],
                         cwd=ROOT, check=True, capture_output=True, text=True).stdout
    return [p for p in out.splitlines() if p]


def read_text_or_empty(p):
    try:
        return (ROOT / p).read_text(errors="ignore")
    except (OSError, UnicodeError):
        return ""


def test_no_plaintext_hidden_tests():
    tracked = git_ls_files()
    assert not [p for p in tracked if "r8_hidden_tests/" in p]
    assert not [p for p in tracked if p.endswith(("goldens.json", "scenarios.py", "seed.sql"))]


# The plan doc quotes this marker inside a code snippet; it is not a key.
AGE_MARKER = "AGE-SECRET" + "-KEY-"
MARKER_EXEMPT = {"docs/superpowers/plans/2026-11-30-r8-airgap-images.md"}


def test_no_keys_or_ports():
    for p in git_ls_files():
        text = read_text_or_empty(p)
        assert not re.search(r"sk-[A-Za-z0-9]{16,}", text), p
        if p not in MARKER_EXEMPT:
            assert AGE_MARKER not in text, p
    assert not [p for p in git_ls_files() if p.startswith("rust/") or "/rust/src/" in p]


def test_gitignore_guards():
    gi = (ROOT / ".gitignore").read_text()
    for entry in ("fixtures/plain/", ".env", "runs/", "*.key", "work/"):
        assert entry in gi


def test_every_pushed_image_passes_the_vulnerability_gate_first():
    """Each workflow step that pushes an image the VM pulls comes after a vuln_scan.sh step in the same job."""
    wf = ROOT / ".github" / "workflows"
    checked = 0
    for name in ("images.yml", "tests-image.yml"):
        jobs = re.split(r"\n  (?=[a-z][a-z-]*:\n)", (wf / name).read_text())
        for job in jobs:
            push = job.find("docker push")
            if push < 0 or job.startswith("crates:"):
                continue  # r8-crates is build-only, never on the VM
            scan = job.find("tests/image/vuln_scan.sh")
            assert 0 <= scan < push, f"{name}: a job pushes without scanning first:\n{job[:200]}"
            checked += 1
    assert checked == 7, checked  # postgres, scorer-rust, egress, sandbox, sandbox-java, runner, tests
    assert (ROOT / ".trivyignore").is_file()
    assert (wf / "vuln-watch.yml").is_file()


def test_exception_files_are_accepted_and_dated():
    """Every .trivyignore* entry is a CVE id; per-image files name who accepted them and a review date."""
    files = sorted(ROOT.glob(".trivyignore*"))
    assert ROOT / ".trivyignore" in files
    for f in files:
        lines = [l.strip() for l in f.read_text().splitlines()]
        entries = [l for l in lines if l and not l.startswith("#")]
        assert all(re.fullmatch(r"CVE-\d{4}-\d{4,}", e) for e in entries), (f.name, entries)
        if entries:
            text = f.read_text()
            assert re.search(r"Accepted by: [^<\s]", text) and re.search(r"Review by: \d{4}-\d{2}-\d{2}", text), f.name
            assert "DRAFT" not in text, f.name
