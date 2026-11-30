import fcntl
import json
import shutil
from pathlib import Path

import pytest

from harness import agentic, cli

ROOT = Path(__file__).resolve().parent.parent
FIX = Path(__file__).resolve().parent / "fixtures" / "records"
PATH_MSG = "R8_HOME must be mounted at the same path on the host (-v /srv/r8:/srv/r8)"
LOCK_MSG = "another r8 run holds R8_HOME/.r8.lock"
# The exact line CI's runner job expects (the same words as r8-tests without a key).
KEY_MISSING_LINE = ("FAIL R8_TESTS_KEY decrypts the hidden tests: R8_TESTS_KEY missing "
                    "(pass -e R8_TESTS_KEY with the hidden-test key)")


@pytest.fixture
def home(tmp_path, monkeypatch):
    h = tmp_path / "r8"
    h.mkdir()
    t = json.loads((ROOT / "config" / "opencode.json").read_text())
    t["providers"]["litellm"]["settings"] = {"baseURL": "https://litellm.corp/v1",
                                             "apiKey": "sk-test-key-for-cli"}
    (h / "opencode.json").write_text(json.dumps(t))
    monkeypatch.setenv("R8_HOME", str(h))
    monkeypatch.setenv("R8_TESTS_KEY", "AGE-test-identity")
    return h


class FakeDocker:
    """Every docker call succeeds unless a rule says otherwise."""

    def __init__(self, rules=()):
        self.calls, self.rules = [], list(rules)

    def __call__(self, *args, timeout=600):
        self.calls.append(args)
        for match, result in self.rules:
            if match(args):
                return result
        if "--list" in args:
            return 0, "490"
        if args[:1] == ("run",) and "--entrypoint" in args and "id" in args:
            return 0, "uid=1000(agent) gid=1000(agent) groups=1000(agent)"
        return 0, "27.0.1"


def _install(monkeypatch, docker):
    monkeypatch.setattr(agentic, "_docker_out", docker)
    monkeypatch.setattr(cli.shutil, "which", lambda name: "/usr/bin/docker")

    def no_attempt(*a, **k):
        raise AssertionError("no attempt may start")
    monkeypatch.setattr(agentic, "run_attempt", no_attempt)


def test_doctor_ok(home, monkeypatch, capsys):
    docker = FakeDocker()
    _install(monkeypatch, docker)
    assert cli.main(["doctor"]) == 0
    out = capsys.readouterr().out
    assert "FAIL" not in out and out.count("ok ") >= 5
    assert not list(home.glob(".r8-home-*"))                       # marker removed


def test_doctor_detects_path_mismatch(home, monkeypatch, capsys):
    docker = FakeDocker([(lambda a: a[:1] == ("run",) and "test" in a and "-f" in a, (1, ""))])
    _install(monkeypatch, docker)
    assert cli.main(["doctor"]) == 2
    assert PATH_MSG in capsys.readouterr().out
    [marker_run] = [c for c in docker.calls if "-f" in c]
    assert f"{home}:/h" in marker_run and marker_run[-1].startswith("/h/.r8-home-")


def test_doctor_requires_absolute_existing_home(home, monkeypatch, capsys):
    _install(monkeypatch, FakeDocker())
    monkeypatch.setenv("R8_HOME", "relative/r8")
    assert cli.main(["doctor"]) == 2
    assert "R8_HOME must be an absolute path" in capsys.readouterr().err
    monkeypatch.setenv("R8_HOME", str(home / "missing"))
    assert cli.main(["doctor"]) == 2
    assert "does not exist" in capsys.readouterr().err
    monkeypatch.delenv("R8_HOME")
    assert cli.main(["doctor"]) == 2
    assert "R8_HOME is not set" in capsys.readouterr().err


def test_doctor_key_and_images(home, monkeypatch, capsys):
    docker = FakeDocker([
        (lambda a: "--list" in a, (65, "age: error: no identity matched any of the recipients")),
        (lambda a: a[:2] == ("image", "inspect") and "r8-egress" in a[-1], (1, "No such image")),
        (lambda a: a[:1] == ("pull",) and "r8-egress" in a[-1], (1, "denied")),
    ])
    _install(monkeypatch, docker)
    assert cli.main(["doctor"]) == 2
    out = capsys.readouterr().out
    assert "R8_TESTS_KEY does not decrypt the hidden tests" in out
    assert "r8-egress" in out and "could not be pulled" in out
    # present images are not pulled
    assert not [c for c in docker.calls if c[:1] == ("pull",) and "r8-sandbox" in c[-1]]


def test_doctor_key_check_ignores_docker_warnings(home, monkeypatch, capsys):
    warning = ("WARNING: The requested image's platform (linux/amd64) does not match the "
               "detected host platform (linux/arm64/v8) and no specific platform was requested")
    _install(monkeypatch, FakeDocker([(lambda a: "--list" in a, (0, f"490\n{warning}"))]))
    assert cli.main(["doctor"]) == 0
    assert "ok   R8_TESTS_KEY decrypts the hidden tests: 490 scenarios" in capsys.readouterr().out


def test_doctor_flags_placeholder_template(home, monkeypatch, capsys):
    (home / "opencode.json").unlink()
    _install(monkeypatch, FakeDocker())
    assert cli.main(["doctor"]) == 2
    assert "sk-REPLACE_ME" in capsys.readouterr().out


def test_preflight_requires_key(home, monkeypatch, capsys):
    monkeypatch.delenv("R8_TESTS_KEY")
    docker = FakeDocker()
    _install(monkeypatch, docker)
    assert cli.main(["run", "--model", "litellm/claude-opus-5-5", "--variant", "high"]) == 2
    assert KEY_MISSING_LINE in capsys.readouterr().out.splitlines()
    sandbox = agentic.image("sandbox")
    assert not [c for c in docker.calls if c[:1] == ("run",) and sandbox in c]
    assert not (home / ".r8.lock").exists() or not (home / "runs").exists()


def test_doctor_without_key_fails_only_the_key_check(home, monkeypatch, capsys):
    monkeypatch.delenv("R8_TESTS_KEY")
    docker = FakeDocker()
    _install(monkeypatch, docker)
    assert cli.main(["doctor"]) == 2
    lines = capsys.readouterr().out.splitlines()
    assert [ln for ln in lines if not ln.startswith("ok   ")] == [KEY_MISSING_LINE,
                                                               "doctor: 1 problem(s)"]
    assert not [c for c in docker.calls if "--list" in c]          # nothing to decrypt with


def test_score_requires_key(home, monkeypatch, capsys):
    monkeypatch.delenv("R8_TESTS_KEY")
    _install(monkeypatch, FakeDocker())
    assert cli.main(["score", str(home / "missing.json")]) == 2
    assert "error: R8_TESTS_KEY missing" in capsys.readouterr().err


def test_run_rejects_unknown_variant_before_docker(home, monkeypatch, capsys):
    docker = FakeDocker()
    _install(monkeypatch, docker)
    assert cli.main(["run", "--model", "litellm/claude-opus-5-5", "--variant", "ultra"]) == 2
    assert "variant 'ultra' is not defined" in capsys.readouterr().out
    assert cli.main(["run", "--model", "claude-opus-5-5"]) == 2
    assert "--model must be litellm/<model-id>" in capsys.readouterr().err


def test_lock_refuses_second_run(home, monkeypatch, capsys):
    _install(monkeypatch, FakeDocker())
    with open(home / ".r8.lock", "w") as held:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert cli.main(["run", "--model", "litellm/claude-opus-5-5", "--variant", "high"]) == 2
    assert LOCK_MSG in capsys.readouterr().err


def test_run_attempts_then_leaderboard(home, monkeypatch, capsys):
    _install(monkeypatch, FakeDocker())
    seen = []

    def attempt(r8_home, model_id, variant, time_limit_s=28800, rep=0, **kw):
        seen.append((model_id, variant, time_limit_s, rep, kw["run_id"]))
        rec = json.loads((FIX / "claude-opus-5-5.r8_shogun_rust.20261120T140449Z.json").read_text())
        rec.update(run_id=kw["run_id"], rep=rep, variant=variant, model_name="Claude Opus 5.5")
        out = r8_home / "runs" / model_id / kw["run_id"]
        out.mkdir(parents=True, exist_ok=True)
        sfx = f".r{rep}" if rep else ""
        (out / f"{model_id}.r8_shogun_rust.{kw['run_id']}{sfx}.json").write_text(json.dumps(rec))
        res = agentic.AgenticResult(model_slug=model_id, model_name="Claude Opus 5.5",
                                    run_id=kw["run_id"], rep=rep, ok=True, passed=True)
        return res

    monkeypatch.setattr(agentic, "run_attempt", attempt)
    rc = cli.main(["run", "--model", "litellm/claude-opus-5-5", "--variant", "high",
                   "--time-limit", "120", "--attempts", "2"])
    assert rc == 0
    assert [s[:4] for s in seen] == [("claude-opus-5-5", "high", 120, 0),
                                     ("claude-opus-5-5", "high", 120, 1)]
    assert seen[0][4] == seen[1][4]
    board = (home / "LEADERBOARD.md").read_text()
    assert "| 1 | Claude Opus 5.5 | high | pass |" in board
    assert "sk-test-key-for-cli" not in board


def test_infra_error_stops_the_batch(home, monkeypatch, capsys):
    _install(monkeypatch, FakeDocker())
    n = []

    def attempt(r8_home, model_id, variant, time_limit_s=28800, rep=0, **kw):
        n.append(rep)
        return agentic.AgenticResult(model_slug=model_id, model_name="x", run_id=kw["run_id"],
                                     rep=rep, ok=False,
                                     error="infra: opencode error: provider.auth: bad (status 401)")

    monkeypatch.setattr(agentic, "run_attempt", attempt)
    assert cli.main(["run", "--model", "litellm/claude-opus-5-5", "--attempts", "3"]) == 1
    assert n == [0]
    assert "stopping" in capsys.readouterr().out


def test_leaderboard_command(home, monkeypatch, capsys):
    dest = home / "runs" / "x" / "y"
    dest.mkdir(parents=True)
    for f in FIX.glob("*.json"):
        shutil.copy(f, dest / f.name)
    assert cli.main(["leaderboard"]) == 0
    board = (home / "LEADERBOARD.md").read_text()
    assert "| 6 | GLM-5.3 · oc | high | fail: perms |" in board
    assert board in capsys.readouterr().out


def test_score_command_rescored_record(home, monkeypatch, capsys):
    _install(monkeypatch, FakeDocker())
    from scorers.base import ScoreResult
    rec = json.loads((FIX / "claude-sonnet-5-5.r8_shogun_rust.20261121T071809Z.json").read_text())
    rec["output_text"] = "### FILE: rust/Cargo.toml\n```\n[package]\n```\n"
    rec.update(ok=False, error="infra: scoring: test database did not start (infra)")
    path = home / "runs" / "claude-sonnet-5-5" / rec["run_id"] / "rec.r8_shogun_rust.x.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(rec))

    def scorer(text, model_slug="", workdir=None):
        assert "rust/Cargo.toml" in text and str(workdir).startswith(str(home))
        r = ScoreResult(case_id="r8_shogun_rust", passed=True, score=1.0,
                        checks=dict.fromkeys(agentic.CHECKS, True))
        r.details.update(hidden_passed=490, hidden_total=490)
        return r

    monkeypatch.setattr(agentic, "default_scorer", lambda: scorer)
    assert cli.main(["score", str(path)]) == 0
    data = json.loads(path.read_text())
    assert data["passed"] is True and data["hidden_passed"] == 490
    assert data["ok"] is True and data["error"] is None
    assert data["rescored"][-1]["before"]["passed"] is False
    assert "| 1 | Sonnet 5.5 | high | pass |" in (home / "LEADERBOARD.md").read_text()


def test_sigterm_cleans_up_and_is_not_ranked(home, monkeypatch, capsys):
    import os
    import signal
    import time
    from harness import leaderboard
    docker = FakeDocker([
        (lambda a: a[:1] == ("run",) and "sh" in a and "-c" in a,
         (0, "allowed=401 blocked=000 direct=000")),
    ])
    monkeypatch.setattr(agentic, "_docker_out", docker)
    monkeypatch.setattr(cli.shutil, "which", lambda name: "/usr/bin/docker")
    control = {}

    class Proc:
        """The sandbox runs until the runner gets `docker stop` (SIGTERM)."""

        def __init__(self, cmd, **kw):
            c = Path(cmd[cmd.index("-v", cmd.index("-v") + 1) + 1].split(":")[0])
            control["key"] = c / "opencode.json"
            assert control["key"].is_file()
            self.stdout, self.returncode = iter(()), None

        def wait(self, timeout=None):
            os.kill(os.getpid(), signal.SIGTERM)
            time.sleep(5)
            raise AssertionError("SIGTERM did not interrupt the run")

    monkeypatch.setattr(agentic.subprocess, "Popen", Proc)
    before = signal.getsignal(signal.SIGTERM)
    rc = cli.main(["run", "--model", "litellm/claude-opus-5-5", "--variant", "high"])
    assert rc == 130
    assert signal.getsignal(signal.SIGTERM) is before                   # restored
    removed = [c for c in docker.calls if c[:2] == ("rm", "-f")]
    assert any(any(a.startswith("r8-sandbox-") for a in c) and
               any(a.startswith("r8-egress-") for a in c) for c in removed)
    assert any(c[:2] == ("network", "rm") for c in docker.calls)
    assert not control["key"].exists()
    recs = leaderboard.load_records(home)
    assert len(recs) == 1 and recs[0]["ok"] is False and recs[0]["error"].startswith("infra:")
    assert leaderboard.rows(recs) == []
    assert "interrupted" in capsys.readouterr().out


def test_run_removes_a_key_left_by_a_killed_run(home, monkeypatch):
    stale = home / "work" / "20261101T000000Z" / "control" / "opencode.json"
    stale.parent.mkdir(parents=True)
    stale.write_text('{"apiKey": "sk-test-key-for-cli"}')
    _install(monkeypatch, FakeDocker())
    monkeypatch.setattr(agentic, "run_attempt", lambda *a, **k: agentic.AgenticResult(
        model_slug="m", model_name="m", run_id=k["run_id"], ok=True, passed=False))
    assert cli.main(["run", "--model", "litellm/claude-opus-5-5"]) == 0
    assert not stale.exists()


# ------------------------------------------------------ final review: M3-M5 ---
def test_status_lines_are_redacted(home, monkeypatch, capsys):
    _install(monkeypatch, FakeDocker())

    def attempt(r8_home, model_id, variant, time_limit_s=28800, rep=0, **kw):
        return agentic.AgenticResult(
            model_slug=model_id, model_name="x", run_id=kw["run_id"], rep=rep, ok=False,
            error="infra: opencode error: provider.auth: key sk-test-key-for-cli rejected "
                  "(status 401)")

    monkeypatch.setattr(agentic, "run_attempt", attempt)
    assert cli.main(["run", "--model", "litellm/claude-opus-5-5"]) == 1
    out = capsys.readouterr().out
    assert "attempt 1/1" in out and "stopping" in out
    assert "sk-test-key-for-cli" not in out and "[REDACTED]" in out


def test_doctor_requires_env_vars_the_template_names(home, monkeypatch, capsys):
    t = json.loads((home / "opencode.json").read_text())
    t["providers"]["litellm"]["settings"]["apiKey"] = "{env:R8_UNIT_LLM_KEY}"
    (home / "opencode.json").write_text(json.dumps(t))
    monkeypatch.delenv("R8_UNIT_LLM_KEY", raising=False)
    _install(monkeypatch, FakeDocker())
    assert cli.main(["doctor"]) == 2
    want = (f"FAIL opencode.json template: {{env:R8_UNIT_LLM_KEY}} in {home / 'opencode.json'} "
            f"but R8_UNIT_LLM_KEY is not set (pass -e R8_UNIT_LLM_KEY)")
    assert want in capsys.readouterr().out.splitlines()
    monkeypatch.setenv("R8_UNIT_LLM_KEY", "sk-from-the-env-0123")
    assert cli.main(["doctor"]) == 0


def test_leaderboard_and_lock_get_the_owner_of_r8_home(home, monkeypatch):
    chowns = []
    monkeypatch.setattr(agentic.os, "chown",
                        lambda path, uid, gid, **kw: chowns.append((Path(path), uid, gid)))
    monkeypatch.setattr(agentic, "_owner", lambda path: (4242, 4243))
    cli.write_leaderboard(home)
    assert (home / "LEADERBOARD.md", 4242, 4243) in chowns
    lock = cli.acquire_lock(home)
    lock.close()
    assert (home / ".r8.lock", 4242, 4243) in chowns


def test_chown_failure_is_ignored(home, monkeypatch, capsys):
    def chown(*a, **k):
        raise PermissionError("not root")

    monkeypatch.setattr(agentic.os, "chown", chown)
    monkeypatch.setattr(agentic, "_owner", lambda path: (4242, 4243))
    monkeypatch.setenv("R8_DEBUG", "1")
    cli.write_leaderboard(home)
    assert (home / "LEADERBOARD.md").is_file()
    assert "could not give" in capsys.readouterr().err
