"""r8 — run, score and rank r8 attempts on the airgapped VM.

    r8 run --model litellm/<id> [--variant V] [--time-limit S] [--attempts N]
    r8 score <record.json>
    r8 leaderboard
    r8 doctor

R8_HOME (required) is a host directory mounted into r8-runner at the same
path, next to the Docker socket:

    docker run --rm -v /var/run/docker.sock:/var/run/docker.sock \\
      -v /srv/r8:/srv/r8 -e R8_HOME=/srv/r8 -e R8_TESTS_KEY \\
      ghcr.io/abralock/r8-runner:v1.3.0 run --model litellm/claude-opus-5-5 --variant high

`run` = the doctor's checks, the lock (one run per R8_HOME), the attempts,
their scores, and R8_HOME/LEADERBOARD.md rewritten.

SIGTERM (`docker stop` of the runner) and SIGHUP stop a run like Ctrl-C: the
sandbox and the proxy are removed, the key file deleted, and the attempt
recorded as infra. Give the runner time for that (`docker stop -t 60`).
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import os
import shutil
import signal
import sys
import uuid
from pathlib import Path
from typing import IO, Iterator

from . import agentic, config, leaderboard

PATH_MSG = "R8_HOME must be mounted at the same path on the host (-v /srv/r8:/srv/r8)"
LOCK_MSG = "another r8 run holds R8_HOME/.r8.lock"
HIDDEN_TOTAL = "490"
KEY_MISSING = "R8_TESTS_KEY missing (pass -e R8_TESTS_KEY with the hidden-test key)"


class UsageError(RuntimeError):
    pass


def r8_home() -> Path:
    raw = os.environ.get("R8_HOME")
    if not raw:
        raise UsageError("R8_HOME is not set: pass -e R8_HOME=/srv/r8 and mount that directory "
                         "at the same path (-v /srv/r8:/srv/r8)")
    home = Path(raw)
    if not home.is_absolute():
        raise UsageError(f"R8_HOME must be an absolute path (got {raw!r})")
    if not home.is_dir():
        raise UsageError(f"R8_HOME {raw} does not exist (mount it: -v {raw}:{raw})")
    return home


# --------------------------------------------------------------------------- #
# doctor                                                                       #
# --------------------------------------------------------------------------- #
class Doctor:
    def __init__(self) -> None:
        self.failed = 0

    def ok(self, name: str, detail: str = "") -> None:
        print(f"ok   {name}{f': {detail}' if detail else ''}", flush=True)

    def fail(self, name: str, message: str) -> None:
        self.failed += 1
        print(f"FAIL {name}: {message}", flush=True)

    def skip(self, name: str, why: str) -> None:
        self.failed += 1
        print(f"skip {name}: {why}", flush=True)


def _check_images(d: Doctor) -> set[str]:
    present = set()
    for kind in agentic.IMAGES:
        img = agentic.image(kind)
        if agentic._docker_out("image", "inspect", img)[0] == 0:
            d.ok(f"image {img}", "present")
            present.add(kind)
            continue
        rc, out = agentic._docker_out("pull", "--platform", "linux/amd64", img, timeout=1800)
        if rc == 0:
            d.ok(f"image {img}", "pulled")
            present.add(kind)
        else:
            d.fail(f"image {img}", f"not present and could not be pulled: {out[-300:]}")
    return present


def _check_same_path(d: Doctor, home: Path) -> None:
    marker = home / f".r8-home-{uuid.uuid4().hex}"
    try:
        marker.write_text("r8\n", encoding="utf-8")
    except OSError as exc:
        d.fail("R8_HOME same path on the host", f"R8_HOME is not writable: {exc}")
        return
    try:
        rc, _ = agentic._docker_out("run", "--rm", "--network", "none", "-v", f"{home}:/h",
                                    "--entrypoint", "test", agentic.image("postgres"),
                                    "-f", f"/h/{marker.name}", timeout=120)
    finally:
        marker.unlink(missing_ok=True)
    if rc:
        d.fail("R8_HOME same path on the host", PATH_MSG)
    else:
        d.ok("R8_HOME same path on the host", str(home))


def _check_template(d: Doctor, home: Path, model_id: str | None, variant: str | None) -> None:
    try:
        t = config.load_template(home)
        if model_id is not None:
            config.validate(t, model_id, variant)
        else:
            config.litellm_host(t)
    except config.ConfigError as exc:
        d.fail("opencode.json template", str(exc))
        return
    problems = config.placeholder_problems(t)
    if problems:
        d.fail("opencode.json template",
               f"{config.source(t)}: {'; '.join(problems)} (put the LiteLLM baseURL and key "
               f"in {home / 'opencode.json'})")
        return
    unset = [name for name in config.env_refs(t) if not os.environ.get(name)]
    if unset:
        d.fail("opencode.json template", "; ".join(
            f"{{env:{name}}} in {config.source(t)} but {name} is not set (pass -e {name})"
            for name in unset))
        return
    what = f"{config.model_ref(model_id, variant)} " if model_id else ""
    d.ok("opencode.json template", f"{what}via {config.litellm_host(t)} ({config.source(t)})")


def _check_tests_key(d: Doctor) -> None:
    name = "R8_TESTS_KEY decrypts the hidden tests"
    if not os.environ.get("R8_TESTS_KEY"):
        d.fail(name, KEY_MISSING)
        return
    rc, out = agentic._docker_out("run", "--rm", "--network", "none", "-e", "R8_TESTS_KEY",
                                  agentic.image("tests"), "--list", timeout=300)
    # stdout and stderr arrive merged: Docker may add a platform WARNING line
    lines = [ln.strip() for ln in out.splitlines() if ln.strip()]
    last = next((ln for ln in reversed(lines) if not ln.startswith("WARNING:")), "")
    if rc == 0 and HIDDEN_TOTAL in lines:
        d.ok(name, f"{HIDDEN_TOTAL} scenarios")
    elif rc == 65:
        d.fail(name, "R8_TESTS_KEY does not decrypt the hidden tests (wrong key)")
    elif rc == 64:
        d.fail(name, "R8_TESTS_KEY did not reach the r8-tests container")
    else:
        d.fail(name, f"r8-tests --list exited {rc} and printed {last[-200:]!r}, "
                     f"expected {HIDDEN_TOTAL}")


def doctor(home: Path, model_id: str | None = None, variant: str | None = None) -> bool:
    d = Doctor()
    rc, out = (agentic._docker_out("version", "--format", "{{.Server.Version}}", timeout=30)
               if shutil.which("docker") else (127, "docker CLI not found"))
    if rc:
        d.fail("Docker socket reachable", "cannot talk to Docker (mount "
               f"-v /var/run/docker.sock:/var/run/docker.sock): {out[-200:]}")
    else:
        d.ok("Docker socket reachable", f"server {out.strip()}")
    _check_template(d, home, model_id, variant)
    if rc:
        for name in ("images", "R8_HOME same path on the host",
                     "R8_TESTS_KEY decrypts the hidden tests"):
            d.skip(name, "no Docker")
        return False
    present = _check_images(d)
    if "sandbox" in present:
        label = agentic.java_reference_label(agentic.image("sandbox"))
        if label == "none":
            d.ok("sandbox Java reference", "source only (no JVM, Maven or jars; the agent reads "
                 "the original but cannot run it; leaderboard rows are marked †)")
        elif label == "modern":
            d.ok("sandbox Java reference", "runnable, modernised (r8-sandbox-java: the original on "
                 "Java 21 / Spring 7 / Jetty 12 via r8-reference-app; as slide 65)")
        elif label == "patched":
            d.ok("sandbox Java reference", "runnable, patched libraries (r8-sandbox-java: Java 8 "
                 "+ Maven, every library at its newest Java 8 version; as slide 65)")
        else:
            d.ok("sandbox Java reference", "runnable (Java 8 + Maven cache in the image)")
    if "postgres" in present:
        _check_same_path(d, home)
    else:
        d.skip("R8_HOME same path on the host", f"needs {agentic.image('postgres')}")
    if "tests" in present:
        _check_tests_key(d)
    else:
        d.skip("R8_TESTS_KEY decrypts the hidden tests", f"needs {agentic.image('tests')}")
    print("doctor: ok" if not d.failed else f"doctor: {d.failed} problem(s)", flush=True)
    return d.failed == 0


# --------------------------------------------------------------------------- #
# lock, leaderboard                                                            #
# --------------------------------------------------------------------------- #
def acquire_lock(home: Path) -> IO | None:
    """R8_HOME/.r8.lock, held (flock) for the whole run; None if another run
    holds it. A lock file left by a crash is not held, so it does not block."""
    f = open(home / ".r8.lock", "a+", encoding="utf-8")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    f.seek(0)
    f.truncate()
    f.write(f"{os.getpid()}\n")
    f.flush()
    agentic.own_like_home(home, home / ".r8.lock", recursive=False)
    return f


def remove_stale_keys(home: Path) -> None:
    """A run killed outright (SIGKILL) leaves its per-attempt config, with the
    key, in work/<run_id>/control: the lock is ours, so none is in use."""
    for f in (home / "work").glob("*/control/opencode.json"):
        f.unlink(missing_ok=True)


@contextlib.contextmanager
def signals_interrupt() -> Iterator[None]:
    """SIGTERM and SIGHUP raise KeyboardInterrupt (as PID 1 in the runner
    container Python would otherwise ignore SIGTERM until SIGKILL), so the
    attempt's cleanup runs. A repeated signal is ignored while it does."""
    fired = []

    def handler(signum: int, frame: object) -> None:
        if fired:
            return
        fired.append(signum)
        raise KeyboardInterrupt(f"signal {signal.Signals(signum).name}")

    sigs = [signal.SIGTERM, signal.SIGHUP]
    old = {}
    try:
        for sig in sigs:
            old[sig] = signal.signal(sig, handler)
    except ValueError:                              # not the main thread: leave as is
        pass
    try:
        yield
    finally:
        for sig, h in old.items():
            signal.signal(sig, h)


def _secrets(home: Path) -> list[str]:
    try:
        return config.secrets(config.load_template(home))
    except config.ConfigError:
        return []


def write_leaderboard(home: Path) -> str:
    text = leaderboard.render(leaderboard.load_records(home))
    agentic.write_redacted(home / "LEADERBOARD.md", text, _secrets(home))
    agentic.own_like_home(home, home / "LEADERBOARD.md", recursive=False)
    return (home / "LEADERBOARD.md").read_text(encoding="utf-8")


# --------------------------------------------------------------------------- #
# commands                                                                     #
# --------------------------------------------------------------------------- #
def cmd_run(args: argparse.Namespace) -> int:
    if not args.model.startswith(f"{config.PROVIDER}/") or args.model == f"{config.PROVIDER}/":
        raise UsageError(f"--model must be {config.PROVIDER}/<model-id> (got {args.model!r})")
    if args.attempts < 1 or args.time_limit < 1:
        raise UsageError("--attempts and --time-limit must be at least 1")
    model_id = args.model[len(config.PROVIDER) + 1:]
    home = r8_home()
    if not doctor(home, model_id, args.variant):
        return 2
    lock = acquire_lock(home)
    if lock is None:
        raise UsageError(LOCK_MSG)
    try:
        remove_stale_keys(home)
        template = config.load_template(home)
        secrets = config.secrets(template)
        run_id = agentic.new_run_id()
        print(f"r8 run {run_id}: {config.model_ref(model_id, args.variant)}, "
              f"{args.attempts} attempt(s), time limit {args.time_limit / 3600:g} h", flush=True)
        infra = False
        for rep in range(args.attempts):
            try:
                r = agentic.run_attempt(home, model_id, args.variant,
                                        time_limit_s=args.time_limit, rep=rep, run_id=run_id,
                                        template=template)
            except KeyboardInterrupt as exc:
                print(f"interrupted ({exc or 'Ctrl-C'}): attempt {rep + 1} stopped and recorded "
                      "as infra", flush=True)
                write_leaderboard(home)
                return 130
            error = agentic.redact(r.error or "infra", secrets)
            status = (error[:200] if not r.ok else
                      "PASS" if r.passed else
                      f"FAIL ({agentic.redact(r.reason or '', secrets)[:120]})")
            print(f"  attempt {rep + 1}/{args.attempts}: {r.latency_s / 60:.1f} min, "
                  f"{r.num_turns or 0} turns{' [time limit]' if r.timed_out else ''}  {status}",
                  flush=True)
            if r.blocked_hosts:
                print(f"    proxy refused: {', '.join(r.blocked_hosts)}", flush=True)
            if not r.ok:
                infra = True
                if r.error and agentic.limit_re().search(r.error):
                    print(f"stopping: every later attempt would fail the same way: "
                          f"{error[:160]}", flush=True)
                    break
        write_leaderboard(home)
        print(f"wrote {home / 'LEADERBOARD.md'}", flush=True)
        return 1 if infra else 0
    finally:
        lock.close()


def cmd_score(args: argparse.Namespace) -> int:
    home = r8_home()
    if not os.environ.get("R8_TESTS_KEY"):
        raise UsageError(KEY_MISSING)
    record = Path(args.record).resolve()
    if not record.is_file():
        raise UsageError(f"{record}: no such record")
    try:
        data = agentic.rescore(record, home, scorer=agentic.default_scorer(),
                               secrets=_secrets(home))
    except agentic.InfraError as exc:
        print(f"error: infra: {exc}", file=sys.stderr)
        return 1
    hidden = (f"{data.get('hidden_passed')}/{data.get('hidden_total')}"
              if data.get("hidden_total") else "n/a")
    print(f"{record.name}: {'PASS' if data['passed'] else 'FAIL'} "
          f"{leaderboard.result_label(data.get('checks') or {}, bool(data['passed']))}, "
          f"hidden {hidden}", flush=True)
    write_leaderboard(home)
    return 0


def cmd_leaderboard(args: argparse.Namespace) -> int:
    print(write_leaderboard(r8_home()), end="")
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    return 0 if doctor(r8_home()) else 2


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="r8", description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="run attempts, score them, rewrite LEADERBOARD.md")
    run.add_argument("--model", required=True, help="litellm/<model-id> from opencode.json")
    run.add_argument("--variant", help="a thinking variant of that model (default: none)")
    run.add_argument("--time-limit", type=int, default=agentic.DEFAULT_TIME_LIMIT_S,
                     help="seconds per attempt (default 28800 = 8 h; never told to the agent)")
    run.add_argument("--attempts", type=int, default=1)
    run.set_defaults(func=cmd_run)
    score = sub.add_parser("score", help="score a run record's harvested port again")
    score.add_argument("record")
    score.set_defaults(func=cmd_score)
    sub.add_parser("leaderboard", help="rewrite and print R8_HOME/LEADERBOARD.md"
                   ).set_defaults(func=cmd_leaderboard)
    sub.add_parser("doctor", help="check Docker, R8_HOME, the template, the key and the images"
                   ).set_defaults(func=cmd_doctor)
    return ap


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        with signals_interrupt():
            return args.func(args)
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130
    except UsageError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
