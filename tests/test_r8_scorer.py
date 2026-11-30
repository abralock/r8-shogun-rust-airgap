"""scorers/r8_scorer.py with Docker mocked: the cargo mirror path (I3)."""
import json
from pathlib import Path

import pytest

from scorers import r8_scorer

MIRROR = "https://nexus.corp/repository/crates/"
PORT = ("### FILE: rust/Cargo.toml\n```\n[package]\nname = \"port\"\nversion = \"0.1.0\"\n```\n\n"
        "### FILE: rust/Cargo.lock\n```\nversion = 4\n```\n\n"
        "### FILE: rust/src/main.rs\n```\nfn main() {}\n```\n")
META = json.dumps({"packages": [{"name": "port", "targets": [{"name": "port", "kind": ["bin"]}]}]})


class Docker:
    """Every docker call succeeds; cargo build leaves a binary, the service never answers."""

    def __init__(self, fetch=(0, "")):
        self.calls, self.fetch, self.configs = [], fetch, {}

    def __call__(self, *args, timeout=600):
        self.calls.append(args)
        if "cargo" in args:
            sub = args[args.index("cargo") + 1]
            for i, a in enumerate(args):              # what the mounted cargo config said
                if a == "-v" and args[i + 1].endswith(":/usr/local/cargo/config.toml:ro"):
                    self.configs[sub] = Path(args[i + 1].split(":")[0]).read_text()
            if sub == "fetch":
                return self.fetch
            if sub == "build":
                src = next(a for a in args if a.endswith(":/src")).rsplit(":", 1)[0]
                exe = Path(src) / "target" / "release" / "port"
                exe.parent.mkdir(parents=True, exist_ok=True)
                exe.write_text("")
                return 0, "Finished"
            if sub == "test":
                return 0, "test result: ok. 1 passed; 0 failed"
            if sub == "metadata":
                return 0, META
        if args[:1] == ("exec",) and "curl" in args:
            return 1, "000"
        if args[:1] == ("inspect",):
            return 0, "false"
        return 0, ""

    def cargo(self, sub):
        return [i for i, c in enumerate(self.calls) if "cargo" in c and c[c.index("cargo") + 1] == sub]


@pytest.fixture
def docker(monkeypatch):
    d = Docker()
    monkeypatch.setattr(r8_scorer, "_docker", d)
    monkeypatch.setattr(r8_scorer, "_psql_file", lambda *a: (0, ""))
    monkeypatch.setattr(r8_scorer, "_psql_text", lambda *a: (0, ""))
    monkeypatch.setattr(r8_scorer.shutil, "which", lambda name: "/usr/bin/docker")
    monkeypatch.delenv("R8_CARGO_MIRROR", raising=False)
    return d


def _internal_net(d):
    [net] = [c[-1] for c in d.calls if c[:3] == ("network", "create", "--internal")]
    return net


def _flag(call, name):
    return call[call.index(name) + 1]


def test_default_path_is_unchanged(docker, tmp_path):
    res = r8_scorer.score(PORT, model_slug="m", workdir=tmp_path)
    assert res.checks["build"] and res.checks["own_tests"]
    assert docker.cargo("fetch") == [] and "cargo_mirror" not in res.details
    net = _internal_net(docker)
    rust = tmp_path / "rust"
    [b] = docker.cargo("build")
    assert docker.calls[b] == ("run", "--rm", "--network", net, "-v", f"{rust}:/src", "-w", "/src",
                               "-e", f"DATABASE_URL=postgres://ai:ai@{net}-pg:5432/unit",
                               r8_scorer.RUST_IMAGE, "cargo", "build", "--release", "--locked")
    assert not (tmp_path / "cargo-registry").exists()


@pytest.mark.parametrize("how", ["env", "kwarg"])
def test_mirror_fetches_online_then_builds_offline(docker, tmp_path, monkeypatch, how):
    if how == "env":
        monkeypatch.setenv("R8_CARGO_MIRROR", f"sparse+{MIRROR}")
        res = r8_scorer.score(PORT, model_slug="m", workdir=tmp_path)
    else:
        res = r8_scorer.score(PORT, model_slug="m", workdir=tmp_path, cargo_mirror=MIRROR[:-1])
    assert res.details["cargo_mirror"] is True
    net = _internal_net(docker)
    [f] = docker.cargo("fetch")
    [b] = docker.cargo("build")
    [t] = docker.cargo("test")
    assert f < b < t
    fetch, build, test = docker.calls[f], docker.calls[b], docker.calls[t]
    # the fetch: online (not the internal network), fetch only, locked
    assert _flag(fetch, "--network") == "bridge" != net
    assert fetch[fetch.index("cargo"):] == ("cargo", "fetch", "--locked")
    assert "DATABASE_URL" not in " ".join(fetch)
    # build and tests: the internal network, offline, on the fetched crates
    for call in (build, test):
        assert _flag(call, "--network") == net
    registry = [a for a in fetch if a.endswith(":/usr/local/cargo/registry")]
    assert registry and all(registry[0] in c for c in (build, test))
    assert registry[0].startswith(str(tmp_path))
    nexus = f'[source.r8-nexus]\nregistry = "sparse+{MIRROR}"'
    assert nexus in docker.configs["fetch"] and "offline = false" in docker.configs["fetch"]
    assert 'replace-with = "r8-nexus"' in docker.configs["build"]
    assert nexus in docker.configs["build"] and "offline = true" in docker.configs["build"]
    # the per-score registry cache is gone afterwards
    assert not (tmp_path / "cargo-registry").exists()


def test_mirror_unreachable_is_infra(docker, tmp_path, monkeypatch):
    monkeypatch.setenv("R8_CARGO_MIRROR", MIRROR)
    docker.fetch = (101, "error: failed to get `serde` as a dependency\n"
                         "Caused by: [6] Couldn't resolve host name (Could not resolve host: nexus.corp)")
    res = r8_scorer.score(PORT, model_slug="m", workdir=tmp_path)
    assert "(infra)" in res.reason and docker.cargo("build") == []
    from harness import agentic
    assert agentic.scoring_infra(res)


def test_mirror_fetch_failure_of_the_port_is_scored(docker, tmp_path, monkeypatch):
    monkeypatch.setenv("R8_CARGO_MIRROR", MIRROR)
    docker.fetch = (101, "error: no matching package named `not-a-crate` found")
    res = r8_scorer.score(PORT, model_slug="m", workdir=tmp_path)
    assert "(infra)" not in res.reason
    assert "not-a-crate" in res.details["fetch_errors"] and docker.cargo("build")
