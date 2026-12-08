import io
import json
from pathlib import Path

import pytest

from harness import agentic, config
from scorers.base import ScoreResult

ROOT = Path(__file__).resolve().parent.parent
FIX = Path(__file__).resolve().parent / "fixtures"
KEY = "sk-live-abc123def456ghi789"            # what the owner pastes into opencode.json
RUN_ID = "20261130T120000Z"
SFX = "abc123"
AGENT_ID = "uid=1000(agent) gid=1000(agent) groups=1000(agent)"


def _res(**kw):
    return agentic.AgenticResult(model_slug="claude-opus-5-5", model_name="Claude Opus 5.5",
                                 run_id=RUN_ID, **kw)


# ----------------------------------------------------------------- prompts ---
def test_system_note_offline():
    assert "Maven Central" not in agentic.SYSTEM_NOTE
    assert ("Internet access: the sandbox reaches only the model API; it has no other internet. "
            "Rust crates come from a local registry and Maven artifacts from a local repository, "
            "both already in the image.") in agentic.system_note()
    assert "{offline}" not in agentic.system_text()
    prompt = agentic.task_prompt()
    assert "crates.io" not in prompt and "Maven Central" not in prompt
    assert "crates come from a local registry (see AGENTS.md); there is no internet" in prompt
    assert "everything it needs is in the local Maven repository (use `mvn -o`)" in prompt


def test_task_prompt_once():
    system = agentic.system_text()
    assert system.count("## The slice") == 1
    assert system.count("# The task") == 1
    assert system.count("Rewrite one slice of that REST API") == 1
    agents_md = (ROOT / "images" / "sandbox" / "AGENTS.md").read_text(encoding="utf-8")
    assert "# This environment" not in system
    assert agents_md.splitlines()[2] not in system
    assert "## What you deliver" not in system and "## Workspace" in system


# ------------------------------------------------------------ opencode run ---
def test_auth_error_is_infra():
    lines = (FIX / "opencode_stream_auth_error.jsonl").read_text().splitlines()
    res = _res()
    agentic.summarize_opencode(lines, res)
    assert res.ok is False
    assert res.error.startswith("infra:")
    assert "provider.auth" in res.error and "(status 401)" in res.error
    assert agentic.limit_re().search(res.error)


@pytest.mark.parametrize("err,stops", [
    ({"type": "provider.rate-limit", "status": 429,
      "message": "Rate limit exceeded for model claude-opus-5-5. LiteLLM Retried: 3 times"}, True),
    ({"type": "provider.transport",
      "message": "ECONNREFUSED: Unable to connect. Is the computer able to access the url?"}, True),
    ({"type": "unknown", "message": "litellm.BudgetExceededError: Budget has been exceeded"}, True),
    # an outage is infra too, but may pass: the next attempt still runs
    ({"type": "unknown", "status": 503, "message": "litellm.ServiceUnavailableError"}, False),
])
def test_litellm_provider_errors_are_infra(err, stops):
    res = _res()
    agentic.summarize_opencode([json.dumps({"type": "error", "timestamp": 1, "error": err})], res)
    assert res.error.startswith("infra: opencode error:") and res.ok is False
    assert bool(agentic.limit_re().search(res.error)) is stops


def test_context_overflow_is_the_models_problem():
    steps = [json.dumps({"type": "step_finish", "timestamp": 2, "part": {
        "tokens": {"input": 5, "output": 1, "reasoning": 0, "cache": {"read": 0, "write": 0}}}})]
    err = {"type": "provider.invalid-request", "status": 400,
           "message": "litellm.ContextWindowExceededError: maximum context length is 200000 tokens"}
    res = _res()
    agentic.summarize_opencode(steps + [json.dumps({"type": "error", "error": err})], res)
    assert res.error is None and res.agent_error.startswith("opencode error:")


def test_no_model_call_is_infra():
    res = _res()
    agentic.summarize_opencode(["sh: opencode: not found"], res)
    assert res.error.startswith("infra: agent did not run")
    timed = _res(timed_out=True)
    agentic.summarize_opencode([], timed)
    assert timed.error is None


def test_steps_sum_tokens_cost_and_estimate():
    ev = [{"type": "step_start", "timestamp": 1_000_000},
          {"type": "tool_use", "timestamp": 1_010_000, "part": {"state": {
              "time": {"start": 1_003_000, "end": 1_010_000}}}},
          {"type": "step_finish", "timestamp": 1_012_000, "part": {"cost": 0.01, "tokens": {
              "input": 1000, "output": 200, "reasoning": 50, "cache": {"read": 4000, "write": 0}}}},
          {"type": "text", "timestamp": 1_013_000, "part": {"text": "Goal met."}},
          {"type": "step_finish", "timestamp": 1_015_000, "part": {"cost": 0.02, "tokens": {
              "input": 500, "output": 100, "reasoning": 0, "cache": {"read": 6000, "write": 10}}}}]
    res = _res()
    rates = {"input": 4.0, "output": 20.0, "cache_read": 0.2, "cache_write": 5.0}
    agentic.summarize_opencode([json.dumps(e) for e in ev], res, rates)
    assert res.num_turns == 2 and res.tool_calls == 1
    assert (res.input_tokens, res.output_tokens, res.reasoning_tokens) == (1500, 350, 50)
    assert (res.cache_read_tokens, res.cache_write_tokens) == (10000, 10)
    assert res.cost_reported_usd == pytest.approx(0.03)
    assert res.cost_estimate_usd == pytest.approx((1500 * 4 + 350 * 20 + 10000 * 0.2 + 10 * 5) / 1e6)
    assert res.final_message == "Goal met." and res.error is None


# ------------------------------------------------------------ the command ---
def test_names_include_run_id_and_attempt_suffix():
    n = agentic.names(RUN_ID, SFX)
    for name in (n.sandbox, n.network, n.egress):
        assert name.endswith(f"{RUN_ID}-{SFX}")
    assert len({n.sandbox, n.network, n.egress}) == 3
    other = agentic.names(RUN_ID, agentic.new_suffix())
    assert not set(n) & set(other)
    assert len({agentic.new_suffix() for _ in range(50)}) == 50


def _command(tmp_path, variant="high", env=()):
    n = agentic.names(RUN_ID, SFX)
    return agentic.opencode_command(n, tmp_path / "ws", tmp_path / "control",
                                    config.model_ref("claude-opus-5-5", variant),
                                    extra_env=list(env))


def test_command_mounts_only_work_and_gate1(tmp_path):
    cmd = _command(tmp_path)
    mounts = [cmd[i + 1] for i, a in enumerate(cmd) if a in ("-v", "--volume", "--mount")]
    assert mounts == [f"{tmp_path / 'ws'}:/work", f"{tmp_path / 'control'}:/gate1:ro"]
    assert not any(".m2" in a or ".cargo" in a or ".npm" in a for a in cmd)


def test_command_flags_variant_and_network(tmp_path):
    cmd = _command(tmp_path)
    assert cmd[cmd.index("--model") + 1] == "litellm/claude-opus-5-5#high"
    assert cmd[cmd.index("--network") + 1] == f"r8-net-{RUN_ID}-{SFX}"
    envs = [cmd[i + 1] for i, a in enumerate(cmd) if a == "-e"]
    for flag in ("OPENCODE_CONFIG=/gate1/opencode.json", "OPENCODE_DISABLE_PROJECT_CONFIG=1",
                 "OPENCODE_DISABLE_CLAUDE_CODE=1", "OPENCODE_DISABLE_AUTOUPDATE=1",
                 "OPENCODE_DISABLE_MODELS_FETCH=1", "GATE1_POSTGRES=1",
                 f"HTTPS_PROXY=http://r8-egress-{RUN_ID}-{SFX}:8888",
                 f"GATE1_PROXY_HOST=r8-egress-{RUN_ID}-{SFX}", "GATE1_PROXY_PORT=8888"):
        assert flag in envs
    assert not any("R8_TESTS_KEY" in e for e in envs)
    plain = _command(tmp_path, variant=None)
    assert plain[plain.index("--model") + 1] == "litellm/claude-opus-5-5"


def test_allow_hosts_and_mirrors(monkeypatch):
    t = config.load_template(Path("/nonexistent"))
    monkeypatch.delenv("R8_CARGO_MIRROR", raising=False)
    monkeypatch.delenv("R8_MAVEN_MIRROR", raising=False)
    assert agentic.allow_hosts(t) == ["litellm.example.internal"]
    assert agentic.mirror_env() == {}
    monkeypatch.setenv("R8_CARGO_MIRROR", "sparse+https://nexus.corp:8443/repository/crates/")
    monkeypatch.setenv("R8_MAVEN_MIRROR", "https://maven.corp/repository/public/")
    assert agentic.allow_hosts(t) == ["litellm.example.internal", "nexus.corp", "maven.corp"]
    assert set(agentic.mirror_env()) == {"R8_CARGO_MIRROR", "R8_MAVEN_MIRROR"}


def test_redact():
    secrets = [KEY]
    assert KEY not in agentic.redact(f"KEY={KEY}\n", secrets)
    assert "sk-other0123456789" not in agentic.redact("sk-other0123456789", [])
    assert agentic.redact("task-12345678 disk-12345678", []) == "task-12345678 disk-12345678"


# ---------------------------------------------------------- a full attempt ---
class FakeProc:
    """`docker run` of the sandbox: writes the agent's work, prints a stream."""

    def __init__(self, cmd, stream, work):
        ws = Path(cmd[cmd.index("-v") + 1].split(":")[0])
        control = Path(cmd[cmd.index("-v", cmd.index("-v") + 1) + 1].split(":")[0])
        FakeProc.saw_config = json.loads((control / "opencode.json").read_text())
        work(ws)
        self.stdout = io.StringIO(stream)
        self.returncode = 0

    def wait(self, timeout=None):
        return 0


def _stream(leak):
    ev = [{"type": "step_start", "timestamp": 1_000_000},
          {"type": "tool_use", "timestamp": 1_001_000, "part": {"tool": "bash", "state": {
              "output": f"cat /gate1/opencode.json: \"apiKey\": \"{KEY}\"" if leak else "ok",
              "time": {"start": 1_000_100, "end": 1_000_900}}}},
          {"type": "step_finish", "timestamp": 1_002_000, "part": {"cost": 0.5, "tokens": {
              "input": 100, "output": 10, "reasoning": 0, "cache": {"read": 0, "write": 0}}}},
          {"type": "text", "timestamp": 1_003_000, "part": {"text": f"done, key {KEY}"}}]
    return "".join(json.dumps(e) + "\n" for e in ev)


@pytest.fixture
def r8_home(tmp_path, monkeypatch):
    home = tmp_path / "r8"
    home.mkdir()
    t = json.loads((ROOT / "config" / "opencode.json").read_text())
    t["providers"]["litellm"]["settings"] = {"baseURL": "https://litellm.corp/v1", "apiKey": KEY}
    (home / "opencode.json").write_text(json.dumps(t))
    monkeypatch.delenv("R8_CARGO_MIRROR", raising=False)
    monkeypatch.delenv("R8_MAVEN_MIRROR", raising=False)
    calls = []

    def docker(*args, timeout=600):
        calls.append(args)
        if args[:1] == ("logs",):
            return 0, 'CONNECT Established connection to host "litellm.corp" using file descriptor 7'
        if args[:1] == ("run",) and "sh" in args:              # the egress probe
            return 0, "allowed=401 blocked=000 direct=000"
        if args[:1] == ("run",) and "id" in args:              # the sandbox's agent uid
            return 0, AGENT_ID
        return 0, ""

    monkeypatch.setattr(agentic, "_docker_out", docker)
    return home, calls


def _work(ws):
    (ws / "rust" / "src").mkdir(parents=True)
    (ws / "rust" / "Cargo.toml").write_text('[package]\nname = "port"\n')
    (ws / "rust" / "src" / "main.rs").write_text(f'// {KEY}\nfn main() {{}}\n')
    (ws / "rust" / "target").mkdir()
    (ws / "rust" / "target" / "junk").write_text("x")


def test_key_redacted_from_record(r8_home, monkeypatch):
    home, calls = r8_home
    scored = []

    def scorer(text, model_slug="", workdir=None):
        scored.append((text, workdir))
        res = ScoreResult(case_id="r8_shogun_rust", model_slug=model_slug, passed=True, score=1.0,
                          checks=dict.fromkeys(agentic.CHECKS, True))
        res.details.update(hidden_passed=490, hidden_total=490)
        return res

    monkeypatch.setattr(agentic.subprocess, "Popen",
                        lambda cmd, **kw: FakeProc(cmd, _stream(leak=True), _work))
    res = agentic.run_attempt(home, "claude-opus-5-5", "high", time_limit_s=60, rep=0,
                              run_id=RUN_ID, scorer=scorer)
    assert res.ok and res.passed and res.error is None
    assert (res.hidden_passed, res.hidden_total) == (490, 490)
    assert res.variant == "high" and res.mirror is False and res.provider == "litellm"
    assert res.model_name == "Claude Opus 5.5" and res.egress_hosts == ["litellm.corp"]
    # the sandbox got the key in its config; the scorer got the real code
    assert FakeProc.saw_config["providers"]["litellm"]["settings"]["apiKey"] == KEY
    assert KEY in scored[0][0] and "rust/target" not in scored[0][0]
    assert str(scored[0][1]).startswith(str(home / "work"))
    # what is left on disk: the record, its stream and port.txt, all without the key
    out = home / "runs" / "claude-opus-5-5" / RUN_ID
    record = out / f"claude-opus-5-5.r8_shogun_rust.{RUN_ID}.json"
    assert record.is_file() and (out / "port.txt").is_file()
    assert (out / f"claude-opus-5-5.r8_shogun_rust.{RUN_ID}.stream.jsonl").is_file()
    assert "### FILE: rust/src/main.rs" in (out / "port.txt").read_text()
    for f in home.rglob("*"):
        if f.is_file() and f != home / "opencode.json":
            assert KEY not in f.read_text(errors="ignore"), f
    assert not (home / "work" / RUN_ID / "control" / "opencode.json").exists()
    # egress: allowlist = the LiteLLM host, names carry the run id
    run_egress = [c for c in calls if c[:2] == ("run", "-d")][0]
    tag = f"{RUN_ID}-{res.docker_suffix}"
    assert "R8_ALLOW_HOSTS=litellm.corp" in run_egress and f"r8-egress-{tag}" in run_egress
    assert ("network", "create", "--internal", f"r8-net-{tag}") in calls
    assert json.loads(record.read_text())["docker_suffix"] == res.docker_suffix


def test_infra_attempt_is_recorded_unscored(r8_home, monkeypatch):
    home, _ = r8_home
    stream = (FIX / "opencode_stream_auth_error.jsonl").read_text()
    monkeypatch.setattr(agentic.subprocess, "Popen",
                        lambda cmd, **kw: FakeProc(cmd, stream, lambda ws: None))

    def scorer(*a, **k):
        raise AssertionError("an infra attempt is never scored")

    res = agentic.run_attempt(home, "claude-opus-5-5", None, time_limit_s=60, run_id=RUN_ID,
                              rep=1, scorer=scorer)
    assert not res.ok and res.error.startswith("infra:") and res.passed is None
    rec = home / "runs" / "claude-opus-5-5" / RUN_ID / f"claude-opus-5-5.r8_shogun_rust.{RUN_ID}.r1.json"
    data = json.loads(rec.read_text())
    assert data["ok"] is False and data["variant"] is None
    assert not (rec.parent / "port.r1.txt").exists()                # nothing harvested


def test_mirror_recorded_and_passed_through(r8_home, monkeypatch):
    home, calls = r8_home
    monkeypatch.setenv("R8_MAVEN_MIRROR", "https://maven.corp/repository/public/")
    seen = {}

    def popen(cmd, **kw):
        seen["cmd"] = cmd
        return FakeProc(cmd, _stream(leak=False), lambda ws: None)

    monkeypatch.setattr(agentic.subprocess, "Popen", popen)
    res = agentic.run_attempt(home, "claude-opus-5-5", "low", time_limit_s=60, run_id=RUN_ID,
                              scorer=lambda *a, **k: ScoreResult(case_id="r8_shogun_rust"))
    assert res.mirror is True
    assert "R8_MAVEN_MIRROR=https://maven.corp/repository/public/" in seen["cmd"]
    run_egress = [c for c in calls if c[:2] == ("run", "-d")][0]
    assert "R8_ALLOW_HOSTS=litellm.corp,maven.corp" in run_egress


# ------------------------------------------------- fix round 1: I1 and I2 ---
def test_interrupted_scoring_is_not_ranked_and_can_be_rescored(r8_home, monkeypatch):
    from harness import leaderboard
    home, _ = r8_home
    monkeypatch.setattr(agentic.subprocess, "Popen",
                        lambda cmd, **kw: FakeProc(cmd, _stream(leak=False), _work))

    def scorer(*a, **k):
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        agentic.run_attempt(home, "claude-opus-5-5", "high", time_limit_s=60, run_id=RUN_ID,
                            scorer=scorer)
    rec = agentic.record_path(home, "claude-opus-5-5", RUN_ID, 0)
    data = json.loads(rec.read_text())
    assert data["ok"] is False and data["passed"] is None
    assert data["error"].startswith("infra: scoring:")
    assert leaderboard.rows([data]) == [] and leaderboard.nonstandard_rows([data]) == []
    assert not (home / "work" / RUN_ID / "control" / "opencode.json").exists()

    def good(text, model_slug="", workdir=None):
        r = ScoreResult(case_id="r8_shogun_rust", passed=False, score=0.9,
                        checks={**dict.fromkeys(agentic.CHECKS, True), "crud": False})
        r.details.update(hidden_passed=480, hidden_total=490)
        return r

    again = agentic.rescore(rec, home, scorer=good)
    assert again["ok"] is True and again["error"] is None
    # a 60 s cap is a test run: listed with the non-standard runs, not ranked
    assert leaderboard.rows([again]) == []
    [row] = leaderboard.nonstandard_rows([again])
    assert row.result == "fail: crud" and row.hidden == "480/490"


def test_interrupted_session_is_not_rescorable_into_the_ranking(r8_home, monkeypatch):
    home, _ = r8_home

    class Interrupted(FakeProc):
        def wait(self, timeout=None):
            raise KeyboardInterrupt

    monkeypatch.setattr(agentic.subprocess, "Popen",
                        lambda cmd, **kw: Interrupted(cmd, _stream(leak=False), _work))
    with pytest.raises(KeyboardInterrupt):
        agentic.run_attempt(home, "claude-opus-5-5", "high", time_limit_s=60, run_id=RUN_ID)
    data = json.loads(agentic.record_path(home, "claude-opus-5-5", RUN_ID, 0).read_text())
    assert data["ok"] is False and data["error"] == "infra: interrupted before the attempt finished"


def test_egress_carries_the_cap_the_agent_never_sees(r8_home, monkeypatch):
    home, calls = r8_home
    seen = {}

    def popen(cmd, **kw):
        seen["cmd"] = cmd
        return FakeProc(cmd, _stream(leak=False), lambda ws: None)

    monkeypatch.setattr(agentic.subprocess, "Popen", popen)
    agentic.run_attempt(home, "claude-opus-5-5", "high", time_limit_s=3000, run_id=RUN_ID,
                        scorer=lambda *a, **k: ScoreResult(case_id="r8_shogun_rust"))
    run_egress = [c for c in calls if c[:2] == ("run", "-d")][0]
    i = run_egress.index("--entrypoint")
    assert run_egress[i + 1] == "timeout"
    assert run_egress[-2:] == ("3600", "/usr/local/bin/entrypoint.sh")    # 3000 + 600 grace
    assert not any("3000" in a or "3600" in a or "timeout" in a for a in seen["cmd"])


def test_summarize_does_not_mark_an_attempt_ok():
    steps = [json.dumps({"type": "step_finish", "timestamp": 2, "part": {
        "tokens": {"input": 5, "output": 1, "reasoning": 0, "cache": {"read": 0, "write": 0}}}})]
    res = _res()
    agentic.summarize_opencode(steps, res)
    assert res.error is None and res.ok is False                # ok only once scored


# ------------------------------------------------ final review: I1, M2, M3 ---
def _popen_noop(monkeypatch):
    monkeypatch.setattr(agentic.subprocess, "Popen",
                        lambda cmd, **kw: FakeProc(cmd, _stream(leak=False), lambda ws: None))


def _no_score(*a, **k):
    return ScoreResult(case_id="r8_shogun_rust")


def test_runs_in_the_same_second_get_distinct_names(r8_home, monkeypatch, tmp_path):
    """Two R8_HOMEs, one run id (same second): no shared container or network."""
    home, calls = r8_home
    other = tmp_path / "r8-b"
    other.mkdir()
    (other / "opencode.json").write_text((home / "opencode.json").read_text())
    _popen_noop(monkeypatch)
    a = agentic.run_attempt(home, "claude-opus-5-5", "high", time_limit_s=60, run_id=RUN_ID,
                            scorer=_no_score)
    b = agentic.run_attempt(other, "claude-opus-5-5", "high", time_limit_s=60, run_id=RUN_ID,
                            scorer=_no_score)
    assert a.docker_suffix and b.docker_suffix and a.docker_suffix != b.docker_suffix
    nets = [c[-1] for c in calls if c[:2] == ("network", "create")]
    assert nets == [f"r8-net-{RUN_ID}-{a.docker_suffix}", f"r8-net-{RUN_ID}-{b.docker_suffix}"]
    egresses = [c[c.index("--name") + 1] for c in calls if c[:2] == ("run", "-d")]
    assert len(set(egresses)) == 2


@pytest.mark.parametrize("fail_at", ["network", "egress"])
def test_name_collision_never_removes_the_other_runs_resources(r8_home, monkeypatch, fail_at):
    """A create that fails (the name belongs to another run) is not ours to remove."""
    home, calls = r8_home
    base = agentic._docker_out

    def docker(*args, timeout=600):
        if fail_at == "network" and args[:2] == ("network", "create"):
            calls.append(args)
            return 1, f"Error response from daemon: network with name {args[-1]} already exists"
        if fail_at == "egress" and args[:2] == ("run", "-d"):
            calls.append(args)
            return 125, "Conflict. The container name is already in use by container 0123abcd"
        return base(*args, timeout=timeout)

    monkeypatch.setattr(agentic, "_docker_out", docker)

    def popen(cmd, **kw):
        raise AssertionError("no sandbox may start")

    monkeypatch.setattr(agentic.subprocess, "Popen", popen)
    res = agentic.run_attempt(home, "claude-opus-5-5", "high", time_limit_s=60, run_id=RUN_ID,
                              scorer=_no_score)
    assert not res.ok and res.error.startswith("infra:")
    n = agentic.names(RUN_ID, res.docker_suffix)
    removed = [c for c in calls if c[:2] == ("rm", "-f")]
    assert not [c for c in removed if n.sandbox in c or n.egress in c]
    net_rm = [c for c in calls if c[:2] == ("network", "rm")]
    if fail_at == "network":
        assert net_rm == []
    else:                                       # our network was created: only it goes
        assert net_rm == [("network", "rm", n.network)]


def test_teardown_removes_only_what_this_attempt_created(monkeypatch):
    calls = []
    monkeypatch.setattr(agentic, "_docker_out", lambda *a, **k: calls.append(a) or (0, ""))
    n = agentic.names(RUN_ID, SFX)
    agentic.teardown(n, agentic.Created())
    assert calls == []
    made = agentic.Created(network=True, egress=True, sandbox=True)
    agentic.teardown(n, made)
    assert calls == [("rm", "-f", n.sandbox, n.egress), ("network", "rm", n.network)]
    agentic.teardown(n, made)                     # a second teardown removes nothing again
    assert len(calls) == 2


def test_control_dir_and_key_file_are_private_to_the_agent_user(r8_home, monkeypatch):
    home, calls = r8_home
    chowns = []
    monkeypatch.setattr(agentic.os, "chown",
                        lambda path, uid, gid, **kw: chowns.append((Path(path), uid, gid)))
    seen = {}

    def popen(cmd, **kw):
        control = Path(cmd[cmd.index("-v", cmd.index("-v") + 1) + 1].split(":")[0])
        seen["dir"] = control.stat().st_mode & 0o777
        seen["key"] = (control / "opencode.json").stat().st_mode & 0o777
        seen["control"] = control
        return FakeProc(cmd, _stream(leak=False), lambda ws: None)

    monkeypatch.setattr(agentic.subprocess, "Popen", popen)
    agentic.run_attempt(home, "claude-opus-5-5", "high", time_limit_s=60, run_id=RUN_ID,
                        scorer=_no_score)
    assert seen["dir"] == 0o700 and seen["key"] == 0o400
    control = seen["control"]
    assert (control, 1000, 1000) in chowns and (control / "opencode.json", 1000, 1000) in chowns
    # the uid comes from the sandbox image itself
    assert [c for c in calls if c[:1] == ("run",) and "--entrypoint" in c
            and c[c.index("--entrypoint") + 1] == "id" and c[-1] == "agent"]


def test_agent_uid_unknown_is_infra(r8_home, monkeypatch):
    home, calls = r8_home
    base = agentic._docker_out
    monkeypatch.setattr(agentic, "_docker_out", lambda *a, **k: (
        (125, "Unable to find image") if a[:1] == ("run",) and "id" in a else base(*a, **k)))
    _popen_noop(monkeypatch)
    res = agentic.run_attempt(home, "claude-opus-5-5", "high", time_limit_s=60, run_id=RUN_ID,
                              scorer=_no_score)
    assert not res.ok and "agent" in res.error and res.error.startswith("infra:")


def test_outputs_get_the_owner_of_r8_home(r8_home, monkeypatch):
    home, _ = r8_home
    chowns = []

    def chown(path, uid, gid, **kw):
        chowns.append((Path(path), uid, gid))
        if uid == 4242 and Path(path).name == "port.txt":
            raise PermissionError("best effort: ignored")

    monkeypatch.setattr(agentic.os, "chown", chown)
    monkeypatch.setattr(agentic, "_owner", lambda path: (4242, 4243))
    monkeypatch.setattr(agentic.subprocess, "Popen",
                        lambda cmd, **kw: FakeProc(cmd, _stream(leak=False), _work))
    res = agentic.run_attempt(home, "claude-opus-5-5", "high", time_limit_s=60, run_id=RUN_ID,
                              scorer=_no_score)
    assert res.error is None
    mine = {p for p, uid, gid in chowns if (uid, gid) == (4242, 4243)}
    out = agentic.record_path(home, "claude-opus-5-5", RUN_ID, 0)
    for p in (out, out.with_suffix(".stream.jsonl"), out.parent / "port.txt", out.parent,
              home / "runs" / "claude-opus-5-5", home / "runs", home / "work"):
        assert p in mine, p
    assert home not in mine and home / "opencode.json" not in mine


def test_probe_url_is_an_argument_not_shell_text(monkeypatch):
    t = json.loads((ROOT / "config" / "opencode.json").read_text())
    evil = "https://litellm.corp/v1'; touch /tmp/pwned; echo '"
    t["providers"]["litellm"]["settings"] = {"baseURL": evil, "apiKey": KEY}
    calls = []

    def docker(*args, timeout=600):
        calls.append(args)
        return 0, "allowed=401 blocked=000 direct=000"

    monkeypatch.setattr(agentic, "_docker_out", docker)
    agentic.check_egress(agentic.names(RUN_ID, SFX), t)
    [probe] = calls
    script = probe[probe.index("-c") + 1]
    assert evil not in script and "pwned" not in script
    assert probe[probe.index("-c") + 2:] == ("probe", evil, agentic.EGRESS_PROBE_BLOCKED)


def test_cargo_mirror_reaches_the_scorer_and_the_record(r8_home, monkeypatch):
    home, _ = r8_home
    url = "sparse+https://nexus.corp/repository/crates/"
    monkeypatch.setenv("R8_CARGO_MIRROR", url)
    monkeypatch.setattr(agentic.subprocess, "Popen",
                        lambda cmd, **kw: FakeProc(cmd, _stream(leak=False), _work))
    seen = []

    def scorer(text, model_slug="", workdir=None, **kw):
        seen.append(kw.get("cargo_mirror"))
        return ScoreResult(case_id="r8_shogun_rust", passed=False, score=0.0)

    res = agentic.run_attempt(home, "claude-opus-5-5", "high", time_limit_s=60, run_id=RUN_ID,
                              scorer=scorer)
    assert seen == [url] and res.cargo_mirror == url and res.mirror is True
    # r8 score later, without the variable: the record still says which mirror
    monkeypatch.delenv("R8_CARGO_MIRROR")
    rec = agentic.record_path(home, "claude-opus-5-5", RUN_ID, 0)
    agentic.rescore(rec, home, scorer=scorer)
    assert seen[-1] == url


def test_no_cargo_mirror_scorer_gets_no_extra_argument(r8_home, monkeypatch):
    home, _ = r8_home
    monkeypatch.setattr(agentic.subprocess, "Popen",
                        lambda cmd, **kw: FakeProc(cmd, _stream(leak=False), _work))

    def scorer(text, model_slug="", workdir=None):     # the old signature still works
        return ScoreResult(case_id="r8_shogun_rust", passed=False, score=0.0)

    res = agentic.run_attempt(home, "claude-opus-5-5", "high", time_limit_s=60, run_id=RUN_ID,
                              scorer=scorer)
    assert res.ok and res.cargo_mirror is None


# ------------------------------------------- v1.1.0: source-only sandbox ---
def test_source_only_prompt_never_offers_to_run_the_original():
    system = agentic.system_text(agentic.SOURCE_ONLY)
    for gone in ("jetty:run", "/opt/java8", "mvn", "Maven", "you can run it", "You may run"):
        assert gone not in system, gone
    assert ("Rust crates come from a local registry, already in the image." in system)
    assert "The original cannot be run here: this sandbox has no Java runtime" in system
    assert agentic.RUN_SENTENCE_SOURCE_ONLY in system
    assert system.count("## The slice") == 1 and system.count("## Workspace") == 1
    # the runnable prompt is unchanged
    assert agentic.RUN_SENTENCE in agentic.system_text()
    assert "jetty:run" in agentic.system_text()


@pytest.mark.parametrize("label,expected", [("none\n", "source-only"), ("", "runnable"),
                                            ("<no value>", "runnable"), ("patched\n", "runnable"),
                                            ("modern\n", "runnable-modern")])
def test_java_reference_from_the_image_label(monkeypatch, label, expected):
    seen = []
    monkeypatch.setattr(agentic, "_docker_out", lambda *a, **k: seen.append(a) or (0, label))
    assert agentic.java_reference("img") == expected
    assert seen[0][:2] == ("image", "inspect") and "r8.java.reference" in seen[0][3]


def test_source_only_attempt_drops_maven_mirror_and_is_recorded(r8_home, monkeypatch):
    home, calls = r8_home
    base = agentic._docker_out

    def docker(*args, timeout=600):
        if args[:2] == ("image", "inspect") and "r8.java.reference" in " ".join(args):
            return 0, "none"
        return base(*args, timeout=timeout)

    monkeypatch.setattr(agentic, "_docker_out", docker)
    monkeypatch.setenv("R8_MAVEN_MIRROR", "https://maven.corp/repository/public/")
    seen = {}

    def popen(cmd, **kw):
        seen["cmd"] = cmd
        seen["system"] = (home / "work" / RUN_ID / "control" / "system.md").read_text()
        return FakeProc(cmd, _stream(leak=False), lambda ws: None)

    monkeypatch.setattr(agentic.subprocess, "Popen", popen)
    res = agentic.run_attempt(home, "claude-opus-5-5", "low", time_limit_s=60, run_id=RUN_ID,
                              scorer=lambda *a, **k: ScoreResult(case_id="r8_shogun_rust"))
    assert res.java_reference == "source-only" and res.mirror is False
    assert not any("R8_MAVEN_MIRROR" in a for a in seen["cmd"])
    assert "jetty:run" not in seen["system"] and "cannot be run here" in seen["system"]
    run_egress = [c for c in calls if c[:2] == ("run", "-d")][0]
    assert "R8_ALLOW_HOSTS=litellm.corp" in run_egress
    rec = home / "runs" / "claude-opus-5-5" / RUN_ID / f"claude-opus-5-5.r8_shogun_rust.{RUN_ID}.json"
    assert json.loads(rec.read_text())["java_reference"] == "source-only"


def test_java_reference_label_is_the_raw_label_or_empty(monkeypatch):
    monkeypatch.setattr(agentic, "_docker_out", lambda *a, **k: (0, "patched\n"))
    assert agentic.java_reference_label("img") == "patched"
    monkeypatch.setattr(agentic, "_docker_out", lambda *a, **k: (1, "No such image"))
    assert agentic.java_reference_label("img") == ""


def test_modern_sandbox_prompt_offers_r8_reference_app():
    system = agentic.system_text(agentic.MODERN)
    assert "r8-reference-app" in system and "R8_JDBC_URL=jdbc:postgresql://localhost:5432/ref" in system
    assert "jetty:run" not in system and "/opt/java8" not in system
    assert agentic.RUN_SENTENCE in system          # the agent may run and compare, as on slide 65
    assert "Maven artifacts from a local repository" in system
    assert system.count("## Workspace") == 1
    # only the source-only sandbox gets the dagger
    from harness import leaderboard
    assert not leaderboard.source_only({"java_reference": agentic.MODERN})
    assert leaderboard.source_only({"java_reference": agentic.SOURCE_ONLY})
