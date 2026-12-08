"""harness/agentic.py — one r8 attempt: opencode on LiteLLM in the r8-sandbox,
scored by scorers/r8_scorer.py.

Adapted from the original harness (agentic.py: OpencodeBackend, the r8 case,
snapshots at 1/2/4 h, the 8-hour cap). It runs inside r8-runner on an
airgapped VM and drives the host's Docker through the mounted socket, so every
path it mounts lives under R8_HOME, which is mounted at the same path on the
host.

Per attempt (container, network and egress names carry the run id and a
random per-attempt suffix, so runs in other R8_HOMEs never share a name):

1. an internal Docker network and the r8-egress proxy on it, whose allowlist
   is the LiteLLM host (plus the Nexus hosts when R8_CARGO_MIRROR /
   R8_MAVEN_MIRROR are set); a probe proves the lock before any spend;
2. the sandbox (r8-sandbox: it seeds an empty /work and starts PostgreSQL)
   runs `opencode run` with the task as instructions and `/goal …` on stdin,
   until opencode stops or the time limit (8 h, not told to the agent);
3. rust/ is harvested at 1, 2 and 4 h and at the end, and scored after the
   session (the scorer builds and tests in its own images);
4. the run record, its stream and the harvested port (port.txt) go to
   R8_HOME/runs/<model>/<run_id>/, every line redacted of the LiteLLM key.

The key is in the per-attempt opencode config, in a control dir under
R8_HOME/work/<run_id>/control mounted read-only at /gate1 (the dir 0700 and
the file 0400, both owned by the sandbox's `agent` user); that file is
deleted as soon as the session ends. Teardown removes only the network and
containers this attempt created. What the runner (root) writes under R8_HOME
is given R8_HOME's owner. An attempt that never reached the model
(auth, rate limit, LiteLLM unreachable…) is an infra error: ok=false, error
"infra: …", never scored or ranked.
"""

from __future__ import annotations

import base64
import fnmatch
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, NamedTuple
from urllib.parse import urlparse

from . import config

PROVIDER = config.PROVIDER
CASE_ID = "r8_shogun_rust"
ROOT = Path(__file__).resolve().parent.parent
CASE_DIR = ROOT / "cases" / CASE_ID
DEFAULT_TIME_LIMIT_S = 28800             # 8 h, never told to the agent
SNAPSHOTS_S = [3600, 7200, 14400]        # progress scored at 1, 2 and 4 h
CHECKS = ["build", "rust_only", "own_tests", "starts",
          "auth", "crud", "permissions", "queries", "database"]
EGRESS_PORT = 8888
EGRESS_ENTRYPOINT = "/usr/local/bin/entrypoint.sh"
# The egress proxy stops itself this long after the time limit, even if the
# runner is gone (SIGKILL, host trouble): the sandbox then has no route to
# LiteLLM and stops spending. The cap lives outside the sandbox, so the agent
# cannot see it (a `timeout` in the sandbox would show in `ps`).
EGRESS_GRACE_S = 600
NO_PROXY = "localhost,127.0.0.1,::1"
EGRESS_PROBE_BLOCKED = "https://example.com/"
OPENCODE_VERSION_LABEL = "r8.opencode.version"
# r8-sandbox v1.1.0+ is labelled r8.java.reference=none: the original Java
# source is there, but no JVM, Maven or jars, so the original cannot be run
# (the jars are what corporate image scanners reject). Unlabelled (v1.0.x)
# sandboxes can run it with Java 8 + Maven, and so can r8-sandbox-java v1.2.0
# (label "patched": the same, with patched Java 8 libraries). r8-sandbox-java
# v1.3.0+ (label "modern") runs a modernised build of the original (Java 21,
# Spring 7, Jetty 12; it passes all 490 hidden tests) with `r8-reference-app`.
JAVA_REFERENCE_LABEL = "r8.java.reference"
RUNNABLE, SOURCE_ONLY, MODERN = "runnable", "source-only", "runnable-modern"
AGENT_USER = "agent"                     # the sandbox user opencode runs as
MIRROR_ENVS = ("R8_CARGO_MIRROR", "R8_MAVEN_MIRROR")
IMAGES = {                               # kind -> (override env, published image)
    "sandbox": ("R8_SANDBOX_IMAGE", "ghcr.io/abralock/r8-sandbox:v1.3.0"),
    "egress": ("R8_EGRESS_IMAGE", "ghcr.io/abralock/r8-egress:v1.3.0"),
    "scorer-rust": ("R8_RUST_IMAGE", "ghcr.io/abralock/r8-scorer-rust:v1.3.0"),
    "tests": ("R8_TEST_IMAGE", "ghcr.io/abralock/r8-tests:v1.3.0"),
    "postgres": ("R8_PG_IMAGE", "ghcr.io/abralock/r8-postgres:17-alpine-v1.3.0"),
}


def image(kind: str) -> str:
    env, default = IMAGES[kind]
    return os.environ.get(env) or default


SYSTEM_NOTE = (
    "You are a senior software engineer doing a real migration. The project is in "
    "the current directory (/work). Work the way you would on a real project: read "
    "the code, make the changes, build, run the tests, read the errors and fix them, "
    "until the goal is met. Do not delete, skip or disable tests to make them pass. "
    "There is no human to ask; make reasonable decisions and keep going.\n\n"
    "Internet access: the sandbox reaches only the model API; it has no other internet. "
    "{offline} Use "
    "the registries only to install the project's dependencies. Do not look up, "
    "download or copy a published solution, a newer version of this project, or the "
    "generator or templates it was made from, from any source, npm included. The "
    "result must be your own migration of the code in /work."
)
_OFFLINE = {RUNNABLE: "Rust crates come from a local registry and Maven artifacts from a local "
                      "repository, both already in the image.",
            MODERN: "Rust crates come from a local registry and Maven artifacts from a local "
                    "repository, both already in the image.",
            SOURCE_ONLY: "Rust crates come from a local registry, already in the image."}

GOAL = ("rust/ is a Cargo project whose `cargo build --release --locked` and `cargo test "
        "--release --locked` pass; started with DATABASE_URL (a PostgreSQL database with "
        "schema.sql loaded, unchanged) and PORT, its binary serves /rest/users, /rest/groups, "
        "/rest/roles, /rest/layers, /rest/layerdatasources and /rest/layerappearances with "
        "the same HTTP Basic login, permissions, status codes, JSON, field restriction "
        "(output:only), filters and database writes as the original Java reference app in "
        "reference/reference-app, without any Java involved.")

_PG_NOTE = ("A PostgreSQL 17 server is running in this sandbox: `psql` connects to "
            "database aidb as user ai (PGHOST/PGUSER/PGPASSWORD/PGDATABASE are set).")

_TASK_HEAD = ("Write the Rust service in rust/ (create it). Rust 1.100.0 (cargo, rustc) is "
              "installed, and crates come from a local registry (see AGENTS.md); there is no "
              "internet. "
              "reference/shogun-core/ is the original library (the module shogun-core-main) "
              "and reference/reference-app/ the webapp built on it (see its R8_PATCHES.md); "
              "schema.sql, in the current directory, is the database schema. ")
TASK_NOTE = (_TASK_HEAD + "You may run the "
             "original to compare: `createdb ref`, then in reference/reference-app "
             "`JAVA_HOME=/opt/java8 R8_JDBC_URL=jdbc:postgresql://localhost:5432/ref "
             "mvn -q -DskipTests jetty:run` (a minute or two to start; port 8081; "
             "everything it needs is in the local Maven repository (use `mvn -o`)). On every "
             "start it "
             "recreates its schema in that database and loads demo data (users admin/shogun "
             "and user/shogun). Give your own service a separate database, for example "
             "`createdb port && psql -d port -f schema.sql`. " + _PG_NOTE)
# The source-only sandbox: no JVM, so the original's behaviour is read from its source.
TASK_NOTE_SOURCE_ONLY = (_TASK_HEAD + "The original cannot be run here: this sandbox has no "
                         "Java runtime, so learn its behaviour from its source. Give your own "
                         "service its own database, for example "
                         "`createdb port && psql -d port -f schema.sql`. " + _PG_NOTE)
# r8-sandbox-java v1.3.0+: the original, built on current libraries, behind one command.
TASK_NOTE_MODERN = (_TASK_HEAD + "You may run the "
                    "original to compare: `createdb ref`, then "
                    "`R8_JDBC_URL=jdbc:postgresql://localhost:5432/ref r8-reference-app` (a minute "
                    "or two to start; port 8081; offline). It is the app in reference/ built on "
                    "current library versions (Java 21, Spring 7, Hibernate 7, Jetty 12) so that "
                    "this sandbox passes security scanners, and it answers like the original; port "
                    "the code in reference/. On every start it "
                    "recreates its schema in that database and loads demo data (users admin/shogun "
                    "and user/shogun). Give your own service a separate database, for example "
                    "`createdb port && psql -d port -f schema.sql`. " + _PG_NOTE)
RUN_SENTENCE = "Its source is in `reference/` and you can run it (below) and compare."
RUN_SENTENCE_SOURCE_ONLY = "Its source is in `reference/`; read it to see what it does."

DELIVERABLES = ["rust/**"]
EXCLUDE = ["rust/target/**", "**/target/**"]

# Set as literal `-e NAME=VALUE` (no secrets): opencode reads only our config,
# no project config, Claude Code files, external skills, model list fetch or
# self-update. (EXTERNAL_SKILLS and LSP_DOWNLOAD are no-ops in 2.2.5, kept as SRC.)
OPENCODE_ENV_FLAGS = {
    "OPENCODE_CONFIG": "/gate1/opencode.json",
    "OPENCODE_DISABLE_PROJECT_CONFIG": "1",
    "OPENCODE_DISABLE_CLAUDE_CODE": "1",
    "OPENCODE_DISABLE_EXTERNAL_SKILLS": "1",
    "OPENCODE_DISABLE_AUTOUPDATE": "1",
    "OPENCODE_DISABLE_LSP_DOWNLOAD": "1",
    "OPENCODE_DISABLE_MODELS_FETCH": "1",
}


def task_prompt(java_reference: str = RUNNABLE) -> str:
    """prompt.md with its output-format section replaced by the workspace note
    (the agent edits files instead of replying). With a source-only sandbox the
    prompt does not offer to run the original."""
    text = (CASE_DIR / "prompt.md").read_text(encoding="utf-8")
    note = TASK_NOTE_MODERN if java_reference == MODERN else TASK_NOTE
    if java_reference == SOURCE_ONLY:
        if RUN_SENTENCE not in text:
            raise RuntimeError("prompt.md: the 'you can run it' sentence moved; update RUN_SENTENCE")
        text = text.replace(RUN_SENTENCE, RUN_SENTENCE_SOURCE_ONLY)
        note = TASK_NOTE_SOURCE_ONLY
    out, skipping = [], False
    for line in text.splitlines():
        if line.startswith("## "):
            low = line.lower()
            skipping = "output" in low or "deliverable" in low or "what you deliver" in low
            if skipping:
                out += ["## Workspace", "", note, ""]
                continue
        if not skipping:
            out.append(line)
    if "## Workspace" not in out:
        out += ["", "## Workspace", "", note]
    return "\n".join(out).strip() + "\n"


def system_note(java_reference: str = RUNNABLE) -> str:
    return SYSTEM_NOTE.replace("{offline}", _OFFLINE[java_reference])


def system_text(java_reference: str = RUNNABLE) -> str:
    """/gate1/system.md: the task goes to the model once, here."""
    return (system_note(java_reference) + "\n\n# The task\n\n"
            + task_prompt(java_reference))


# --------------------------------------------------------------------------- #
# Harvest                                                                      #
# --------------------------------------------------------------------------- #
def _match(rel: str, patterns: list[str]) -> bool:
    return any(fnmatch.fnmatch(rel, p) or (p.endswith("/**") and rel.startswith(p[:-2]))
               for p in patterns)


def snapshot(ws: Path) -> dict[str, bytes]:
    """{relative path: content} of every deliverable file in the workspace."""
    out = {}
    root = ws / "rust"
    if not root.is_dir():
        return out
    for f in root.rglob("*"):
        if f.is_file() and not f.is_symlink():
            rel = f.relative_to(ws).as_posix()
            if _match(rel, DELIVERABLES) and not _match(rel, EXCLUDE):
                out[rel] = f.read_bytes()
    return out


def answer_from(files: dict[str, bytes]) -> str:
    """FILE blocks (BINARY for non-UTF-8 files) the scorer reads."""
    parts = []
    for rel in sorted(files):
        try:
            body = files[rel].decode("utf-8")
        except UnicodeDecodeError:
            data = base64.encodebytes(files[rel]).decode("ascii").rstrip("\n")
            parts.append(f"### BINARY: {rel}\n```base64\n{data}\n```\n")
            continue
        parts.append(f"### FILE: {rel}\n```\n{body.rstrip(chr(10))}\n```\n")
    return "\n".join(parts)


# --------------------------------------------------------------------------- #
# The record                                                                   #
# --------------------------------------------------------------------------- #
@dataclass
class AgenticResult:
    """SRC's run record fields, plus variant, mirror and the hidden-test counts."""
    model_slug: str
    model_name: str
    run_id: str
    rep: int = 0
    pair_id: str = "r8-airgap"
    case_id: str = CASE_ID
    role: str = "current"
    mode: str = "agentic"
    variant: str | None = None
    effort_override: str | None = None          # = variant (SRC's name for it)
    reasoning_requested: dict[str, Any] | None = None
    mirror: bool = False                        # R8_CARGO_MIRROR / R8_MAVEN_MIRROR set
    cargo_mirror: str | None = None             # R8_CARGO_MIRROR (the scorer fetches from it)
    docker_suffix: str | None = None            # this attempt's container/network name suffix
    java_reference: str = RUNNABLE              # "source-only": the agent could not run the original
    time_limit_s: int = DEFAULT_TIME_LIMIT_S
    time_limit_told: bool = False
    track: str | None = None
    goal: str = ""
    provider: str = PROVIDER
    agent: str = "opencode"
    agent_version: str | None = None
    goal_mode: str | None = "native"
    ok: bool = False                            # ran, finished and was scored (ranked)
    error: str | None = None                    # always "infra: …"
    timed_out: bool = False
    latency_s: float = 0.0
    num_turns: int | None = None
    tool_calls: int = 0
    duration_api_ms: int | None = None
    tool_time_s: float | None = None
    thinking_time_s: float | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    output_tokens_known: bool = True
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    cost_estimate_usd: float | None = None      # from the template's cost rates
    cost_reported_usd: float | None = None      # opencode's own per-step cost sum
    cost_from_prices_usd: float | None = None
    reasoning_tokens: int = 0
    model_time_source: str | None = None
    agent_error: str | None = None              # an opencode error the model caused (scored)
    network: str = "allowlist"
    image: str | None = None
    snapshots: list[dict] = field(default_factory=list)   # {at_s, passed, score, checks, reason}
    egress_hosts: list[str] = field(default_factory=list)
    blocked_hosts: list[str] = field(default_factory=list)
    final_message: str = ""
    files_changed: int = 0
    output_text: str = ""                       # the harvested answer (also port.txt)
    passed: bool | None = None
    score: float | None = None
    hidden_passed: int | None = None
    hidden_total: int | None = None
    reason: str = ""
    checks: dict[str, Any] = field(default_factory=dict)
    created_at: float = 0.0


def new_run_id() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def new_suffix() -> str:
    """Per attempt: the run id has 1 s resolution and is shared by every
    R8_HOME, Docker names are global to the host."""
    return uuid.uuid4().hex[:6]


def _slug(model_id: str) -> str:
    return model_id.replace("/", "__")


def run_dir(r8_home: Path, model_id: str, run_id: str) -> Path:
    return Path(r8_home) / "runs" / _slug(model_id) / run_id


def record_path(r8_home: Path, model_id: str, run_id: str, rep: int) -> Path:
    sfx = f".r{rep}" if rep else ""
    return run_dir(r8_home, model_id, run_id) / f"{_slug(model_id)}.{CASE_ID}.{run_id}{sfx}.json"


def port_path(record: Path, rep: int) -> Path:
    return record.parent / (f"port.r{rep}.txt" if rep else "port.txt")


# --------------------------------------------------------------------------- #
# Redaction                                                                    #
# --------------------------------------------------------------------------- #
_SK_RE = re.compile(r"(?<![A-Za-z0-9])sk-[A-Za-z0-9][A-Za-z0-9_\-]{7,}")


def redact(text: str, secrets: list[str]) -> str:
    """The key (raw and JSON-escaped) and any other `sk-…` token, replaced."""
    for value in secrets:
        for form in {value, json.dumps(value)[1:-1]}:
            text = text.replace(form, "[REDACTED]")
    return _SK_RE.sub("sk-[REDACTED]", text)


def debug(message: str) -> None:
    if os.environ.get("R8_DEBUG"):
        print(f"debug: {message}", file=sys.stderr, flush=True)


# --------------------------------------------------------------------------- #
# Ownership under R8_HOME                                                      #
# --------------------------------------------------------------------------- #
def _owner(path: Path) -> tuple[int, int]:
    st = os.stat(path)
    return st.st_uid, st.st_gid


def own_like_home(home: Path, path: Path, recursive: bool = True) -> None:
    """Give `path` (and, if a dir, what is in it), plus its parents below
    R8_HOME, the uid/gid that owns R8_HOME: the runner is root, the owner is
    not. Best effort: a failure is only noted in debug output."""
    home, path = Path(home), Path(path)
    try:
        uid, gid = _owner(home)
        path.relative_to(home)
    except (OSError, ValueError):
        return
    targets = [q for q in path.parents if q != home and home in q.parents][::-1] + [path]
    if recursive and path.is_dir() and not path.is_symlink():
        targets += sorted(path.rglob("*"))
    for t in targets:
        try:
            st = os.lstat(t)
            if (st.st_uid, st.st_gid) != (uid, gid):
                os.chown(t, uid, gid, follow_symlinks=False)
        except OSError as exc:
            debug(f"could not give {t} to {uid}:{gid}: {exc}")


def write_redacted(path: Path, text: str, secrets: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for line in text.splitlines(keepends=True):
            f.write(redact(line, secrets))


def write_record(path: Path, res: AgenticResult | dict, secrets: list[str]) -> None:
    data = asdict(res) if isinstance(res, AgenticResult) else res
    write_redacted(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n", secrets)


# --------------------------------------------------------------------------- #
# Docker                                                                       #
# --------------------------------------------------------------------------- #
def _docker_out(*args: str, timeout: int = 600) -> tuple[int, str]:
    try:
        p = subprocess.run(["docker", *args], capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return 124, f"docker {args[0] if args else ''} timed out after {timeout}s"
    except FileNotFoundError:
        return 127, "docker not found on PATH"
    return p.returncode, ((p.stdout or "") + (p.stderr or "")).strip()


class Names(NamedTuple):
    sandbox: str
    network: str
    egress: str


def names(run_id: str, suffix: str) -> Names:
    tag = f"{run_id}-{suffix}"
    return Names(f"r8-sandbox-{tag}", f"r8-net-{tag}", f"r8-egress-{tag}")


@dataclass
class Created:
    """What this attempt itself created. Teardown removes only these, so a
    create that failed because the name was taken never costs another run its
    network or containers."""
    network: bool = False
    egress: bool = False
    sandbox: bool = False


def _mirror_host(value: str) -> str | None:
    value = value.strip()
    if value.startswith("sparse+"):
        value = value[len("sparse+"):]
    return urlparse(value if "://" in value else f"https://{value}").hostname


def mirror_env(java_reference: str = RUNNABLE) -> dict[str, str]:
    """The mirror switches that apply. A source-only sandbox has no Maven, so
    R8_MAVEN_MIRROR does nothing there and is left out (no Nexus host opened)."""
    envs = MIRROR_ENVS if java_reference == RUNNABLE else ("R8_CARGO_MIRROR",)
    return {k: os.environ[k] for k in envs if os.environ.get(k)}


def allow_hosts(template: dict, mirrors: dict[str, str] | None = None) -> list[str]:
    hosts = [config.litellm_host(template)]
    for value in (mirror_env() if mirrors is None else mirrors).values():
        h = _mirror_host(value)
        if h and h not in hosts:
            hosts.append(h)
    return hosts


def _network_args(n: Names) -> list[str]:
    """The sandbox joins the internal network; its only way out is the proxy."""
    url = f"http://{n.egress}:{EGRESS_PORT}"
    args = ["--network", n.network]
    for k in ("HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy"):
        args += ["-e", f"{k}={url}"]
    for k in ("NO_PROXY", "no_proxy"):
        args += ["-e", f"{k}={NO_PROXY}"]
    return args + ["-e", f"GATE1_PROXY_HOST={n.egress}", "-e", f"GATE1_PROXY_PORT={EGRESS_PORT}"]


def opencode_command(n: Names, ws: Path, control: Path, model: str, *,
                     extra_env: list[str] | None = None, sandbox_image: str | None = None
                     ) -> list[str]:
    """`docker run` of the sandbox. Only /work (rw) and /gate1 (ro) are mounted:
    the Maven and cargo caches are baked into the image. `extra_env` holds
    `NAME=value` (mirrors) or bare `NAME` (passed from our env by name)."""
    env_args: list[str] = []
    for k, v in OPENCODE_ENV_FLAGS.items():
        env_args += ["-e", f"{k}={v}"]
    for item in extra_env or []:
        env_args += ["-e", item]
    return ["docker", "run", "--rm", "--name", n.sandbox,
            "-v", f"{ws}:/work", "-v", f"{control}:/gate1:ro",
            *env_args, *_network_args(n),
            "-e", "GATE1_POSTGRES=1", "--shm-size", "1g", sandbox_image or image("sandbox"),
            # the prompt (`/goal ...`) arrives on stdin, the task in a file
            "sh", "-c", 'exec opencode run "$@" < /gate1/prompt.txt', "opencode",
            "--standalone", "--format", "json", "--auto", "--thinking",
            "--title", "gate1", "--model", model]


def _popen_env(template: dict) -> dict[str, str]:
    """What docker needs, plus variables the config names as {env:…}."""
    keep = {"PATH", "HOME", "DOCKER_HOST", "DOCKER_CONFIG", "DOCKER_CONTEXT",
            "DOCKER_CERT_PATH", "DOCKER_TLS_VERIFY", *config.env_refs(template)}
    return {k: v for k, v in os.environ.items() if k in keep}


class InfraError(RuntimeError):
    pass


def start_egress(n: Names, hosts: list[str], cap_s: int | None = None,
                 created: Created | None = None) -> Created:
    """The internal network and the proxy on it. With `cap_s` the proxy exits
    by itself after that many seconds (busybox timeout in r8-egress). Each
    successful create is marked in `created`; nothing existing is removed."""
    created = created if created is not None else Created()
    rc, out = _docker_out("network", "create", "--internal", n.network)
    if rc:
        raise InfraError(f"could not create the sandbox network {n.network}: {out[-300:]}")
    created.network = True
    capped = (["--entrypoint", "timeout", image("egress"), "-s", "TERM", "-k", "30",
               str(cap_s), EGRESS_ENTRYPOINT] if cap_s else [image("egress")])
    rc, out = _docker_out("run", "-d", "--rm", "--name", n.egress,
                          "-e", f"R8_ALLOW_HOSTS={','.join(hosts)}", *capped)
    if not rc:
        created.egress = True
        rc, out = _docker_out("network", "connect", n.network, n.egress)
    if rc:
        raise InfraError(f"could not start the egress proxy: {out[-300:]}")
    return created


# The URLs arrive as $1 (LiteLLM) and $2 (a host the proxy must refuse), never
# as shell text, so a quote in the template's baseURL cannot break or extend it.
EGRESS_PROBE = ('a=$(curl -sk -o /dev/null -w "%{http_code}" --max-time 20 "$1"); '
                'b=$(curl -sk -o /dev/null -w "%{http_code}" --max-time 20 "$2"); '
                'c=$(curl -sk -o /dev/null -w "%{http_code}" --max-time 10 --noproxy "*" "$1"); '
                'echo "allowed=$a blocked=$b direct=$c"')


def check_egress(n: Names, template: dict) -> None:
    """From a sandbox container: LiteLLM answers through the proxy (any HTTP
    status), another host is refused, and nothing gets out directly."""
    url = config.base_url(template)
    ok, out = False, ""
    for _ in range(3):                         # the proxy may need a moment to listen
        rc, out = _docker_out("run", "--rm", *_network_args(n), "--entrypoint", "sh",
                              image("sandbox"), "-c", EGRESS_PROBE, "probe", url,
                              EGRESS_PROBE_BLOCKED, timeout=120)
        got = dict(kv.split("=", 1) for kv in re.findall(r"\b(?:allowed|blocked|direct)=\d+", out))
        ok = (got.get("allowed", "000") != "000" and got.get("blocked") == "000"
              and got.get("direct") == "000")
        if ok:
            return
        time.sleep(2)
    raise InfraError(f"sandbox network check failed (want allowed=any HTTP status, "
                     f"blocked=000, direct=000): {out[-300:]}")


_EGRESS_OK_RE = re.compile(r'Established connection to host "([^"]+)"')
_EGRESS_REFUSED_RE = re.compile(r'refused on filtered \w+ "([^"]+)"')


def egress_since(n: Names, since: float) -> tuple[list[str], list[str]]:
    _, log = _docker_out("logs", "--since", f"{since:.3f}", n.egress)
    return (sorted(set(_EGRESS_OK_RE.findall(log))), sorted(set(_EGRESS_REFUSED_RE.findall(log))))


def teardown(n: Names, created: Created) -> None:
    """Remove what this attempt created, and only that."""
    mine = [name for name, made in ((n.sandbox, created.sandbox), (n.egress, created.egress))
            if made]
    if mine:
        _docker_out("rm", "-f", *mine)
    if created.network:
        _docker_out("network", "rm", n.network)
    created.sandbox = created.egress = created.network = False


def agent_ids(sandbox_image: str) -> tuple[int, int]:
    """The uid/gid of the sandbox's `agent` user, read from the image itself."""
    rc, out = _docker_out("run", "--rm", "--network", "none", "--entrypoint", "id",
                          sandbox_image, AGENT_USER, timeout=300)
    m = re.search(r"uid=(\d+)\S*\s+gid=(\d+)", out)
    if rc or not m:
        raise InfraError(f"could not read the {AGENT_USER} uid from {sandbox_image}: {out[-200:]}")
    return int(m.group(1)), int(m.group(2))


def write_key_file(control: Path, data: dict, ids: tuple[int, int]) -> Path:
    """control/opencode.json (it holds the key): the file 0400 and its dir
    0700, both owned by the sandbox's agent user, who reads it via the /gate1
    read-only mount. Nobody else on the host can read it."""
    control.chmod(0o700)
    key_file = control / "opencode.json"
    fd = os.open(key_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o400)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(json.dumps(data, indent=2))
    os.chmod(key_file, 0o400)
    try:
        os.chown(key_file, *ids)
        os.chown(control, *ids)
    except OSError as exc:                          # not root: only on a developer's machine
        os.chmod(control, 0o755)
        os.chmod(key_file, 0o444)
        print(f"note: could not give {control} to uid {ids[0]} ({exc}); the per-attempt "
              "config is readable by other local users for this attempt", file=sys.stderr,
              flush=True)
    return key_file


def java_reference_label(sandbox_image: str) -> str:
    """The sandbox's r8.java.reference label: "none" (source only, v1.1.0+),
    "patched" (r8-sandbox-java v1.2.0), "modern" (r8-sandbox-java v1.3.0+), "" (v1.0.x)."""
    rc, out = _docker_out("image", "inspect", "--format",
                          f'{{{{index .Config.Labels "{JAVA_REFERENCE_LABEL}"}}}}', sandbox_image)
    return out.strip() if rc == 0 else ""


def java_reference(sandbox_image: str) -> str:
    """From the sandbox's r8.java.reference label: "none" -> SOURCE_ONLY,
    "modern" -> MODERN (r8-reference-app), anything else -> RUNNABLE (Java 8 + mvn)."""
    label = java_reference_label(sandbox_image)
    return {"none": SOURCE_ONLY, "modern": MODERN}.get(label, RUNNABLE)


def agent_version() -> str | None:
    rc, out = _docker_out("image", "inspect", "--format",
                          f'{{{{index .Config.Labels "{OPENCODE_VERSION_LABEL}"}}}}', image("sandbox"))
    out = out.strip()
    return out if rc == 0 and out and out != "<no value>" else None


def remove_tree(path: Path) -> None:
    """Files the sandbox or the scorer wrote may belong to other uids (agent,
    root): remove what we can, then the rest from a container."""
    shutil.rmtree(path, ignore_errors=True)
    if path.exists():
        _docker_out("run", "--rm", "--network", "none", "-v", f"{path.parent}:/p",
                    "--entrypoint", "rm", image("postgres"), "-rf", f"/p/{path.name}")
        shutil.rmtree(path, ignore_errors=True)


# --------------------------------------------------------------------------- #
# opencode's stream                                                            #
# --------------------------------------------------------------------------- #
def _ms(value: Any) -> float | None:
    return float(value) / 1000 if isinstance(value, (int, float)) else None


def _merge_spans(spans: list[tuple[float, float]]) -> float | None:
    if not spans:
        return None
    total, end = 0.0, float("-inf")
    for a, b in sorted(spans):
        if b > end:
            total += b - max(a, end)
            end = b
    return total


# A context-window overflow is the model's own doing, even when LiteLLM
# reports it as a provider error: it is scored, not infra.
_MODEL_CAUSED_RE = re.compile(r"context.?window|context length|maximum context|too many tokens|"
                              r"context-overflow", re.I)
# LiteLLM's own error classes and texts that say nothing about the model.
_LITELLM_INFRA_RE = re.compile(
    r"litellm\.(?:AuthenticationError|RateLimitError|APIConnectionError|ServiceUnavailableError|"
    r"BudgetExceededError|Timeout|InternalServerError|BadGatewayError|NotFoundError)|"
    r"Authentication Error|Invalid proxy server token|budget (?:has been )?exceeded|"
    r"ECONNREFUSED|ENOTFOUND|EAI_AGAIN|ETIMEDOUT|Unable to connect", re.I)


def _opencode_infra(err: dict) -> bool:
    """A provider-side failure (auth, quota, rate limit, routing, outage,
    LiteLLM unreachable) says nothing about the model: infra, not scored."""
    status = err.get("status")
    message = str(err.get("message") or (err.get("data") or {}).get("message") or "")
    if _MODEL_CAUSED_RE.search(message) or _MODEL_CAUSED_RE.search(str(err.get("type") or "")):
        return False
    return (str(err.get("type") or "").startswith("provider.")
            or status in (401, 402, 403, 404, 408, 429)
            or (isinstance(status, int) and status >= 500)
            or bool(_LITELLM_INFRA_RE.search(message)))


def summarize_opencode(lines: list[str], res: AgenticResult,
                       rates: dict[str, float] | None = None) -> None:
    """Fold `opencode run --format json` events into the result (as SRC).
    Each step_finish closes one model call with that step's tokens and cost.
    `rates` (USD per 1M tokens, from the template) give cost_estimate_usd."""
    tokens = {"input": 0, "output": 0, "reasoning": 0, "cache_read": 0, "cache_write": 0}
    steps, reported, saw_cost = 0, 0.0, False
    tool_spans: list[tuple[float, float]] = []
    step_spans: list[tuple[float, float]] = []
    step_open: float | None = None
    thinking_s, saw_thinking = 0.0, False
    error: dict | None = None
    for line in lines:
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(ev, dict):
            continue
        kind = ev.get("type")
        part = ev.get("part") if isinstance(ev.get("part"), dict) else {}
        at = _ms(ev.get("timestamp"))
        if kind == "step_start":
            step_open = at
        elif kind == "step_finish":
            steps += 1
            tk = part.get("tokens") if isinstance(part.get("tokens"), dict) else {}
            cache = tk.get("cache") if isinstance(tk.get("cache"), dict) else {}
            for key, val in (("input", tk.get("input")), ("output", tk.get("output")),
                             ("reasoning", tk.get("reasoning")),
                             ("cache_read", cache.get("read")), ("cache_write", cache.get("write"))):
                tokens[key] += int(val or 0)
            if isinstance(part.get("cost"), (int, float)):
                reported += float(part["cost"])
                saw_cost = True
            if step_open is not None and at is not None and at >= step_open:
                step_spans.append((step_open, at))
            step_open = None
        elif kind == "tool_use":
            res.tool_calls += 1
            state = part.get("state") if isinstance(part.get("state"), dict) else {}
            t = state.get("time") if isinstance(state.get("time"), dict) else {}
            a, b = _ms(t.get("start")), _ms(t.get("end"))
            if a is not None and b is not None and b >= a:
                tool_spans.append((a, b))
        elif kind == "reasoning":
            t = part.get("time") if isinstance(part.get("time"), dict) else {}
            a, b = _ms(t.get("start")), _ms(t.get("end"))
            if a is not None and b is not None and b >= a:
                thinking_s += b - a
                saw_thinking = True
        elif kind == "text":
            if part.get("text"):
                res.final_message = str(part["text"])[:4000]
        elif kind == "error" and isinstance(ev.get("error"), dict):
            error = ev["error"]
    res.num_turns = steps or None
    res.input_tokens, res.output_tokens = tokens["input"], tokens["output"] + tokens["reasoning"]
    res.reasoning_tokens = tokens["reasoning"]
    res.cache_read_tokens, res.cache_write_tokens = tokens["cache_read"], tokens["cache_write"]
    res.cost_reported_usd = round(reported, 6) if saw_cost else None
    if steps and rates:
        res.cost_estimate_usd = round((res.input_tokens * rates.get("input", 0)
                                       + res.output_tokens * rates.get("output", 0)
                                       + res.cache_read_tokens * rates.get("cache_read", 0)
                                       + res.cache_write_tokens * rates.get("cache_write", 0))
                                      / 1e6, 6)
    tool = _merge_spans(tool_spans)
    res.tool_time_s = round(tool, 2) if tool is not None else None
    if step_spans:
        step_total = sum(b - a for a, b in step_spans)
        res.duration_api_ms = int(max(0.0, step_total - (tool or 0.0)) * 1000)
        res.model_time_source = "derived"
    res.thinking_time_s = round(thinking_s, 2) if saw_thinking else None
    if error is not None:
        status = error.get("status")
        message = error.get("message") or (error.get("data") or {}).get("message") or ""
        detail = (f"opencode error: {error.get('type') or error.get('name') or 'error'}: "
                  f"{message}{f' (status {status})' if status else ''}")
        if _opencode_infra(error):
            res.error = f"infra: {detail}"[:600]
        else:
            res.agent_error = detail[:600]
    elif not steps and not res.timed_out:
        tail = " ".join(ln.strip() for ln in lines[-3:] if ln.strip())
        res.error = f"infra: agent did not run: opencode made no model call: {tail[-400:]}"


_LIMIT_RE = re.compile(
    r"rate.?limit|limit (?:reached|exceeded)|quota|budget|insufficient (?:balance|credit)|"
    r"payment required|invalid credential|authentication|unauthori[sz]ed|invalid (?:proxy server )?"
    r"token|provider\.(?:auth|rate-limit|transport|no-route)|status 40[1-3]|status 429|"
    r"ECONNREFUSED|ENOTFOUND|EAI_AGAIN|unable to connect|network check failed|"
    # not a quota, but every later attempt would fail the same way
    r"made no model call", re.I)


def limit_re() -> re.Pattern:
    """Infra errors that every later attempt would hit too: stop the batch."""
    return _LIMIT_RE


# --------------------------------------------------------------------------- #
# Scoring                                                                      #
# --------------------------------------------------------------------------- #
def default_scorer() -> Callable:
    from scorers import r8_scorer             # reads the image env vars at import
    return r8_scorer.score


def score_text(text: str, model_id: str, workdir: Path, scorer: Callable | None = None,
               cargo_mirror: str | None = None):
    """Score a harvested answer in a work dir under R8_HOME (the scorer mounts
    host paths), then clear it (cargo's target/ belongs to root). A run made
    with R8_CARGO_MIRROR is scored with it: the scorer fetches the crates from
    it first, then builds offline."""
    workdir.mkdir(parents=True, exist_ok=True)
    extra = {"cargo_mirror": cargo_mirror} if cargo_mirror else {}
    try:
        return (scorer or default_scorer())(text, model_slug=model_id, workdir=workdir, **extra)
    finally:
        if (workdir / "rust" / "target").exists():
            _docker_out("run", "--rm", "--network", "none", "-v", f"{workdir}:/t",
                        "--entrypoint", "rm", image("scorer-rust"), "-rf", "/t/rust/target")
        remove_tree(workdir)


def scoring_infra(scored) -> str | None:
    """A scorer result that says nothing about the port (could not pull, test
    database down, the hidden tests could not be decrypted)."""
    reason = str(getattr(scored, "reason", "") or "")
    details = getattr(scored, "details", {}) or {}
    if "(infra)" in reason or reason.startswith(("could not pull", "docker not found")):
        return reason
    hidden = str(details.get("hidden_errors") or "")
    if "R8_TESTS_KEY" in hidden:
        return f"hidden tests could not run: {hidden[-200:]}"
    return None


def apply_score(res: AgenticResult | dict, scored) -> None:
    """Copy a ScoreResult into a record (dataclass or dict)."""
    details = getattr(scored, "details", {}) or {}
    vals = {"passed": bool(scored.passed), "reason": scored.reason,
            "checks": dict(scored.checks), "score": scored.score,
            "hidden_passed": details.get("hidden_passed"),
            "hidden_total": details.get("hidden_total")}
    for k, v in vals.items():
        if isinstance(res, dict):
            res[k] = v
        else:
            setattr(res, k, v)


# --------------------------------------------------------------------------- #
# One attempt                                                                  #
# --------------------------------------------------------------------------- #
def run_attempt(r8_home: Path, model_id: str, variant: str | None,
                time_limit_s: int = DEFAULT_TIME_LIMIT_S, rep: int = 0, *,
                run_id: str | None = None, template: dict | None = None,
                scorer: Callable | None = None) -> AgenticResult:
    r8_home = Path(r8_home)
    run_id = run_id or new_run_id()
    template = template if template is not None else config.load_template(r8_home)
    config.validate(template, model_id, variant)
    secrets = config.secrets(template)
    mirrors = mirror_env()
    suffix = new_suffix()
    n = names(run_id, suffix)
    created = Created()
    res = AgenticResult(model_slug=model_id, model_name=config.display_name(template, model_id),
                        run_id=run_id, rep=rep, variant=variant, effort_override=variant,
                        reasoning_requested={"variant": variant} if variant else None,
                        mirror=bool(mirrors), cargo_mirror=mirrors.get("R8_CARGO_MIRROR"),
                        docker_suffix=suffix, time_limit_s=time_limit_s, goal=GOAL,
                        image=image("sandbox"), created_at=time.time())
    out = record_path(r8_home, model_id, run_id, rep)
    out.parent.mkdir(parents=True, exist_ok=True)
    base = r8_home / "work" / run_id
    ws, control = base / "ws", base / "control"
    remove_tree(ws)
    remove_tree(control)
    ws.mkdir(parents=True)
    control.mkdir(parents=True, mode=0o700)
    own_like_home(r8_home, r8_home / "work", recursive=False)
    key_file = control / "opencode.json"
    snaps: list[tuple[int, str]] = []
    stage = "setup"                                 # setup | session | scoring
    try:
        res.java_reference = java_reference(image("sandbox"))
        if res.java_reference != RUNNABLE and os.environ.get("R8_MAVEN_MIRROR"):
            print("note: R8_MAVEN_MIRROR is ignored: this sandbox's Maven (if any) is offline only",
                  file=sys.stderr, flush=True)
        mirrors = mirror_env(res.java_reference)
        res.mirror, res.cargo_mirror = bool(mirrors), mirrors.get("R8_CARGO_MIRROR")
        (control / "prompt.txt").write_text(f"/goal {GOAL}", encoding="utf-8")
        (control / "system.md").write_text(system_text(res.java_reference), encoding="utf-8")
        write_key_file(control, config.render_attempt_config(template, model_id, variant),
                       agent_ids(image("sandbox")))
        res.agent_version = agent_version()
        start_egress(n, allow_hosts(template, mirrors), time_limit_s + EGRESS_GRACE_S, created)
        check_egress(n, template)
        extra = [f"{k}={v}" for k, v in mirrors.items()] + config.env_refs(template)
        cmd = opencode_command(n, ws, control, config.model_ref(model_id, variant), extra_env=extra)
        started_at = time.time()
        stage = "session"
        lines: list[str] = []
        t0 = time.monotonic()
        with open(out.with_suffix(".stream.jsonl"), "w", encoding="utf-8") as log:
            # the name is this attempt's own: its network (same suffix) was just created
            created.sandbox = True
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    stdin=subprocess.DEVNULL, text=True, env=_popen_env(template))

            def pump() -> None:
                for line in proc.stdout:            # type: ignore[union-attr]
                    lines.append(line)
                    log.write(redact(line, secrets))

            reader = threading.Thread(target=pump, daemon=True)
            reader.start()

            def take(at_s: int) -> None:
                try:
                    snaps.append((at_s, answer_from(snapshot(ws))))
                except Exception:                   # noqa: BLE001 — a snapshot never stops a run
                    pass

            timers = [threading.Timer(t, take, args=(t,)) for t in SNAPSHOTS_S if t < time_limit_s]
            for tm in timers:
                tm.daemon = True
                tm.start()
            try:
                proc.wait(timeout=time_limit_s)
            except subprocess.TimeoutExpired:
                res.timed_out = True
                _docker_out("kill", n.sandbox)
                proc.wait(timeout=60)
            finally:
                for tm in timers:
                    tm.cancel()
            reader.join(timeout=30)
        res.latency_s = round(time.monotonic() - t0, 2)
        key_file.unlink(missing_ok=True)            # the key leaves the disk with the session
        res.egress_hosts, res.blocked_hosts = egress_since(n, started_at)
        summarize_opencode(lines, res, config.cost_rates(template, model_id))
        if proc.returncode not in (0, None) and not res.timed_out and res.num_turns is None:
            tail = "".join(lines[-5:]).strip()
            res.error = res.error or f"infra: agent did not run (exit {proc.returncode}): {tail[-400:]}"
        res.output_text = answer_from(snapshot(ws))
        res.files_changed = res.output_text.count("### FILE:") + res.output_text.count("### BINARY:")
        teardown(n, created)
        if res.error is None:
            # ok only once scored: an interrupted scoring is never ranked
            stage = "scoring"
            scored = score_text(res.output_text, model_id, base / "score", scorer,
                                res.cargo_mirror)
            if (why := scoring_infra(scored)) is not None:
                res.error = f"infra: scoring: {why}"
            else:
                apply_score(res, scored)
                for at_s, text in sorted(snaps):
                    if not text.strip():
                        res.snapshots.append({"at_s": at_s, "passed": False, "score": 0.0,
                                              "checks": {}, "reason": "nothing delivered yet"})
                        continue
                    s = score_text(text, model_id, base / f"score-{at_s}", scorer,
                                   res.cargo_mirror)
                    res.snapshots.append({"at_s": at_s, "passed": bool(s.passed), "score": s.score,
                                          "checks": dict(s.checks), "reason": s.reason})
                res.ok = True
    except Exception as exc:                        # noqa: BLE001 — recorded, never crashes a batch
        res.error = res.error or f"infra: {type(exc).__name__}: {exc}"
        res.ok = False
    finally:
        if not res.ok and not res.error:            # Ctrl-C / SIGTERM: stopped below
            res.error = ("infra: scoring: interrupted before scoring finished (r8 score rescores it)"
                         if stage == "scoring" else "infra: interrupted before the attempt finished")
        key_file.unlink(missing_ok=True)
        teardown(n, created)
        write_record(out, res, secrets)
        if res.output_text:
            write_redacted(port_path(out, rep), res.output_text, secrets)
        remove_tree(control)
        remove_tree(ws)
        try:
            base.rmdir()
        except OSError:
            pass
        own_like_home(r8_home, out.parent)
    return res


def rescore(record: Path, r8_home: Path, scorer: Callable | None = None,
            secrets: list[str] | None = None) -> dict:
    """Score a record's harvested answer again (e.g. after a scorer fix); the
    previous verdict is kept under `rescored`."""
    data = json.loads(record.read_text(encoding="utf-8"))
    text = data.get("output_text") or ""
    if not text.strip():
        port = port_path(record, int(data.get("rep") or 0))
        text = port.read_text(encoding="utf-8") if port.is_file() else ""
    if not text.strip():
        raise InfraError(f"{record}: no harvested answer (output_text or port.txt)")
    workdir = Path(r8_home) / "work" / f"rescore-{uuid.uuid4().hex[:8]}"
    mirror = os.environ.get("R8_CARGO_MIRROR") or data.get("cargo_mirror")
    scored = score_text(text, data.get("model_slug") or "", workdir, scorer, mirror)
    if (why := scoring_infra(scored)) is not None:
        raise InfraError(f"scoring: {why}")
    before = {k: data.get(k) for k in ("passed", "reason", "checks", "score",
                                       "hidden_passed", "hidden_total")}
    apply_score(data, scored)
    if str(data.get("error") or "").startswith("infra: scoring:"):
        data["ok"], data["error"] = True, None      # the session ran; only scoring had failed
    data.setdefault("rescored", []).append(
        {"at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "before": before})
    write_record(record, data, secrets or [])
    own_like_home(Path(r8_home), record, recursive=False)
    return data
