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
