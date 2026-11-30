# r8 Airgap Images Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A new public repo `abralock/r8-shogun-rust-airgap` that builds public
linux/amd64 images on ghcr.io. Pulled into an airgapped network, they run the
r8 shogun-core Java→Rust screening with opencode against a LiteLLM endpoint
and produce a slide-65-style scored leaderboard.

**Architecture:** The original Gate 1 split is kept. A sandbox image holds the
agent: opencode, Rust with an offline crate registry, Java 8 with an offline
Maven cache, the reference app and PostgreSQL. A Java-free Rust image runs
scorer checks 1–4. A tests image holds the 490 hidden tests age-encrypted and
runs checks 5–9. An egress proxy lets the sandbox reach only the LiteLLM host.
A runner image carries a trimmed Python harness that drives all of them
through the host's Docker socket. GitHub Actions builds, checks and pushes
everything.

**Tech Stack:**
- Docker / buildx and GitHub Actions
- Python 3.12 (harness, pytest)
- Rust 1.100.0 with `cargo-local-registry`
- opencode 2.2.5
- age
- tinyproxy
- PostgreSQL 17
- Temurin Java 8 + Maven 3.8

**Spec:** `docs/design.md`, the approved design. Copy it from
`/Users/abrahamlock/Developer/Code/cicd/airgaped-cooperate/docs/2026-11-30-r8-airgap-images-design.md`
in Task 1.

## Global Constraints

- **Paths:**
  - `SRC` = `/Users/abrahamlock/Developer/Code/cicd/airgaped-cooperate/ai-model-lifecycle/ai-model-lifecycle/`
    is **read-only**: never edit, commit, branch or push there.
  - `REPO` = `/Users/abrahamlock/Developer/Code/cicd/airgaped-cooperate/r8-shogun-rust-airgap/`,
    GitHub `abralock/r8-shogun-rust-airgap`, **public**.
- **Images:**
  - linux/amd64 only, public, `ghcr.io/abralock/<name>`
  - tags `v1.0.0` and `sha-<7-char sha>`
  - names: `r8-crates`, `r8-sandbox`, `r8-scorer-rust`, `r8-tests`, `r8-egress`, `r8-runner`, `r8-postgres`
- **Pins:**
  - Rust 1.100.0, opencode 2.2.5 (GitHub release binary + SHA256SUMS check, as in `SRC/docker/agent/Dockerfile`)
  - PostgreSQL 17, Temurin Java 8, Maven 3.8
  - Python 3.12, `psycopg[binary]==3.2.3`
  - shogun-core `d1881aa2f2c41d00d308ff7f794c34c76dd5a925` from `https://github.com/terrestris/shogun-core`
- **Never in git or in any image layer:**
  - plaintext hidden tests (`r8_hidden_tests/`)
  - saved model ports
  - the age identity
  - any `sk-…` key
- **Run rules:** 8-hour cap `28800` s, not told to the agent. Snapshots at
  `3600, 7200, 14400` s. Pass = all 9 checks:
  `build, rust_only, own_tests, starts, auth, crud, permissions, queries, database`.
- **Leaderboard columns, in order:** `Rank | Model | Thinking | Result | Checks passed | Hidden tests | Time (min) | TTFS (min) | Pass@ 1h | Pass@ 2h | Pass@ 4h | Input | Output | Turns | Cost`.
- **Sandbox network:** the sandbox reaches only the LiteLLM host, plus the
  Nexus hosts when `R8_CARGO_MIRROR` / `R8_MAVEN_MIRROR` are set.
- **One attempt at a time per `R8_HOME`:** a lock file
  `R8_HOME/.r8.lock`; a second run exits 2 with "another r8 run holds R8_HOME/.r8.lock".
- **Commits:** every commit message ends with:
  `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`
  and `Claude-Session: https://claude.ai/code/session_01UTmTqyjbkf1fPAR9GjGp1S`

## Review Focus

1. **`R8_HOME` mounted at a different path inside the runner than on the
   host.** The harness passes host paths to `docker run -v`, so a mismatch
   silently gives the sandbox an empty `/work`. Expected: `r8 run` and
   `r8 doctor` refuse with "R8_HOME must be mounted at the same path on the
   host". Tested in Task 7 (`test_doctor_detects_path_mismatch`).
2. **`opencode.json` missing or malformed, or `--model` / `--variant` not in
   it.** Expected: a clear error naming the file and the missing id *before*
   any container starts, so an 8-hour slot isn't wasted. Tested in Task 7
   (`test_unknown_model_rejected`, `test_unknown_variant_rejected`).
3. **`R8_TESTS_KEY` missing or wrong, discovered only after an 8-hour
   attempt.** Expected: `r8 run` checks that the key decrypts before
   starting. If scoring still fails, the run record is kept and
   `r8 score <record>` rescores it. Tested in Task 2 (image) and Task 7
   (`test_preflight_requires_key`).
4. **LiteLLM answers 401, 429 or is unreachable.** Expected: the attempt is
   recorded `ok=false` as an infra error and left off the leaderboard, never
   ranked as a model fail. Tested in Task 7 (`test_auth_error_is_infra`).
5. **The `sk-…` key echoed in opencode's stream or error text.** Expected: no
   file under `R8_HOME/runs` contains it. Tested in Task 7
   (`test_key_redacted_from_record`).

---

## File Structure (REPO)

```
README.md                          human guide: pull, configure, run, read the board
.gitignore                         fixtures/plain/, .env, runs/, *.key, work/
docs/design.md                     the approved spec
docs/superpowers/plans/…           this plan
cases/r8_shogun_rust/              copied from SRC: prompt.md, SPEC.md, schema.sql, reference-app/
config/opencode.json               example template (LiteLLM provider + models + variants)
crates/helpers/Cargo.toml, Cargo.lock   helper crates baked into the registry
fixtures/cargo-locks/*.lock        Cargo.lock of each saved r8 port (deps only, no code)
fixtures/r8_hidden_tests.tar.age   encrypted hidden tests (ASCII armor)
scorers/__init__.py, base.py, r8_scorer.py, fixtures/r8_selftest/   from SRC, adapted
harness/__init__.py
harness/config.py                  opencode template load/validate/render, LiteLLM host, secrets
harness/agentic.py                 trimmed SRC/agentic.py: r8 + opencode/LiteLLM only
harness/leaderboard.py             slide-65 renderer
harness/cli.py                     `r8 run|score|leaderboard|doctor`
images/crates/Dockerfile           builds the offline registry → /registry (FROM scratch output)
images/sandbox/{Dockerfile,entrypoint.sh,AGENTS.md,cargo-config.toml,maven-settings.xml}
images/scorer-rust/Dockerfile
images/tests/{Dockerfile,entrypoint.sh}
images/egress/{Dockerfile,entrypoint.sh,tinyproxy.conf}
images/runner/Dockerfile
tools/encrypt_tests.sh             local only: tar + age-encrypt SRC hidden tests
tools/extract_locks.py             local only: pull Cargo.lock out of SRC run records
tools/local_verify.sh              local only: arm64 rescoring of a saved port + smoke run
tests/                             pytest (unit) + tests/image/*.sh (image checks used by CI)
.github/workflows/tests-image.yml  builds + pushes r8-tests (first)
.github/workflows/images.yml       builds, checks, pushes everything else
```

---

### Task 1: Repo bootstrap and hygiene guard

**Files:**
- Create: `REPO/` (git init), `.gitignore`, `README.md` (stub: title + "see docs/design.md"), `docs/design.md`, `docs/superpowers/plans/2026-11-30-r8-airgap-images.md`
- Copy from SRC (byte-for-byte): `cases/r8_shogun_rust/{prompt.md,SPEC.md,schema.sql,reference-app/}`, `scorers/{__init__.py,base.py,r8_scorer.py}`, `scorers/fixtures/r8_selftest/`
- Test: `tests/test_repo_hygiene.py`

**Interfaces:**
- Produces: the repo skeleton every later task adds to. `tests/test_repo_hygiene.py` runs in CI from Task 8 onward.

- [ ] **Step 1: Create the directory, `git init -b main`, copy the files listed above.** Do not copy `SRC/scorers/fixtures/r8_hidden_tests/`.
- [ ] **Step 2: Write `tests/test_repo_hygiene.py`**

```python
def test_no_plaintext_hidden_tests():
    tracked = git_ls_files()
    assert not [p for p in tracked if "r8_hidden_tests/" in p]
    assert not [p for p in tracked if p.endswith(("goldens.json", "scenarios.py", "seed.sql"))]

def test_no_keys_or_ports():
    for p in git_ls_files():
        text = read_text_or_empty(p)
        assert not re.search(r"sk-[A-Za-z0-9]{16,}", text), p
        assert "AGE-SECRET-KEY-" not in text, p
    assert not [p for p in git_ls_files() if p.startswith("rust/") or "/rust/src/" in p]

def test_gitignore_guards():
    gi = Path(".gitignore").read_text()
    for entry in ("fixtures/plain/", ".env", "runs/", "*.key", "work/"):
        assert entry in gi
```

- [ ] **Step 3: Run** `python -m pytest tests/test_repo_hygiene.py -v`. Expected: PASS once `.gitignore` is written. Check it fails first by temporarily leaving `.gitignore` empty.
- [ ] **Step 4: Create the public repo and push**

```bash
gh repo create abralock/r8-shogun-rust-airgap --public --source . --description "r8 shogun-core Java→Rust screening for airgapped LiteLLM + opencode"
git add -A && git commit -m "chore: bootstrap r8 airgap repo from ai-model-lifecycle r8 sources" && git push -u origin main
```

Expected: `gh repo view abralock/r8-shogun-rust-airgap --json visibility` → `PUBLIC`.

---

### Task 2: Encrypted hidden tests and the `r8-tests` image (published first)

**Files:**
- Create: `tools/encrypt_tests.sh`, `fixtures/r8_hidden_tests.tar.age`, `images/tests/Dockerfile`, `images/tests/entrypoint.sh`, `.github/workflows/tests-image.yml`, `tests/image/tests_image.sh`
- Modify: `scorers/r8_scorer.py` (hidden-test `docker run`, around SRC line 223)

**Interfaces:**
- Produces:
  - `ghcr.io/abralock/r8-tests:v1.0.0`. Entrypoint contract: env `R8_TESTS_KEY` (an age X25519 identity string); args passed straight to `runner.py` (`--base-url … --dsn … --check --report /out/report.json --ready-timeout 30`).
  - Exit codes: `64` with stderr `R8_TESTS_KEY missing`, `65` with `R8_TESTS_KEY cannot decrypt the hidden tests`.
  - `r8_scorer.py` constant `TEST_IMAGE = os.environ.get("R8_TEST_IMAGE", "ghcr.io/abralock/r8-tests:v1.0.0")`. It passes `-e R8_TESTS_KEY` by name and no longer mounts `/tests`.
- Key location on the Mac: `~/.config/r8-airgap/tests.key`. Never in REPO.

- [ ] **Step 1: Write `tests/image/tests_image.sh`.** Given an image tag (and optionally `KEY_FILE`), it asserts:
  - `docker run --rm IMG --help` with no key → exit 64, stderr contains `R8_TESTS_KEY missing`
  - with a freshly generated wrong key → exit 65
  - `docker save IMG | tar -xO | grep -a -c 'def scenario'` → `0`, and `grep -a -c '"category"'` → `0` (no plaintext in any layer)
  - only when `KEY_FILE` is set: `R8_TESTS_KEY="$(cat $KEY_FILE)" docker run -e R8_TESTS_KEY IMG --list` prints `490` (the key by name, never on a command line)
- [ ] **Step 2: Run it against a placeholder image** (`busybox`). Expected: FAIL.
- [ ] **Step 3: Write `tools/encrypt_tests.sh`.**
  - If `~/.config/r8-airgap/tests.key` is absent, create it with `age-keygen -o` (mode 600) and print its public key.
  - `tar -C SRC/scorers/fixtures -cf - r8_hidden_tests | age -a -r <pubkey> > fixtures/r8_hidden_tests.tar.age`
  - Refuse to run if the output path is outside REPO.
  - Run it.
- [ ] **Step 4: Write `images/tests/Dockerfile` and `images/tests/entrypoint.sh`.**
  - `python:3.12-slim`, `pip install psycopg[binary]==3.2.3 age`. Install the age binary via apt `age`; bookworm has it.
  - COPY the `.age` file to `/opt/r8/hidden.tar.age`.
  - The entrypoint checks the key, decrypts into `/dev/shm/tests` (`age -d -i <(printf %s "$R8_TESTS_KEY")`), `cd` there, and `exec python runner.py "$@"`.
  - Add `--list` handling if `runner.py` lacks it: print the scenario count.
- [ ] **Step 5: Build locally for amd64** (`docker buildx build --platform linux/amd64 --load -t r8-tests:dev images/tests`). Run `KEY_FILE=~/.config/r8-airgap/tests.key tests/image/tests_image.sh r8-tests:dev`. Expected: all assertions PASS.
- [ ] **Step 6: Change `scorers/r8_scorer.py`.**
  - Use the `TEST_IMAGE` default above.
  - Replace `-v {TESTS}:/tests:ro` with `-e R8_TESTS_KEY`.
  - Drop the `TESTS` build step in the image loop: the image is pulled, never built here.
- [ ] **Step 7: Write `.github/workflows/tests-image.yml`.**
  - On push to `main` touching `images/tests/**` or `fixtures/*.age`.
  - `permissions: packages: write`. `docker/login-action` with `GITHUB_TOKEN`, `docker/build-push-action` with `platforms: linux/amd64`, tags `v1.0.0` + `sha-…`.
  - Then run `tests/image/tests_image.sh` without `KEY_FILE`.
- [ ] **Step 8: Commit and push. Wait for the workflow** (`gh run watch`). Then check `docker logout ghcr.io; docker pull --platform linux/amd64 ghcr.io/abralock/r8-tests:v1.0.0`.
  - Expected: the pull succeeds.
  - If it is denied, the package is private: ask the owner to set it public (GitHub → Packages → r8-tests → Package settings → Change visibility).
- [ ] **Step 9: Owner checkpoint (scanner).** Ask the owner to pull `ghcr.io/abralock/r8-tests:v1.0.0` inside the corporate network and report pass or block. Continue with Tasks 3–7 meanwhile. A block changes only this image's packaging.

---

### Task 3: Offline crate registry (`r8-crates`)

**Files:**
- Create: `tools/extract_locks.py`, `fixtures/cargo-locks/*.lock`, `crates/helpers/Cargo.toml`, `crates/helpers/Cargo.lock`, `crates/helpers/src/lib.rs` (empty), `images/crates/Dockerfile`, `tests/image/crate_coverage.sh`, `tests/test_extract_locks.py`

**Interfaces:**
- Consumes: `scorers.base.parse_files(output_text) -> dict[str, str]` (copied in Task 1).
- Produces:
  - image `ghcr.io/abralock/r8-crates:v1.0.0`, `FROM scratch`, holding `/registry` (a `cargo-local-registry` tree: `index/` + `*.crate`) and `/cargo-config.toml`:

```toml
[source.crates-io]
replace-with = "r8-local"
[source.r8-local]
local-registry = "/opt/cargo-registry"
[net]
offline = true
```

  - Every later Rust image does `COPY --from=ghcr.io/abralock/r8-crates:<tag> /registry /opt/cargo-registry` and installs `/cargo-config.toml` as `$CARGO_HOME/config.toml`.
- `extract_locks.py` signature: `extract(src_runs: Path, out_dir: Path) -> list[Path]`.
  - It writes one `<model_slug>-<run_id>[-r<rep>].lock` per r8 record, from `parse_files(rec["output_text"])["rust/Cargo.lock"]`.
  - It never writes any other file from the record.

- [ ] **Step 1: Write `tests/test_extract_locks.py`.**
  - Build a fake record with `output_text` containing `### FILE: rust/Cargo.lock` and `### FILE: rust/src/main.rs` blocks.
  - Assert exactly one `.lock` file is written, its content equals the lock block, and no `.rs` content appears in `out_dir`.
- [ ] **Step 2: Run it. Expected: FAIL** (module missing).
- [ ] **Step 3: Implement `tools/extract_locks.py`.**
  - CLI: `python -I tools/extract_locks.py SRC/runs fixtures/cargo-locks`.
  - It selects records where `case_id == "r8_shogun_rust"`. 11 records exist today.
- [ ] **Step 4: Run the test, then run the tool against SRC.** Expected: PASS, then 11 `.lock` files.
- [ ] **Step 5: Write `crates/helpers/Cargo.toml`.**
  - Dependencies, latest versions that build on 1.100: `chrono` (serde), `uuid` (v4, serde), `thiserror`, `anyhow`, `tracing`, `tracing-subscriber` (env-filter), `tower`, `tower-http` (cors, trace), `base64`, `regex`, `once_cell`, `serde_with`, `async-trait`, `argon2`, `bcrypt`, `reqwest` (json, rustls-tls, no default features), `axum`, `sqlx` (postgres, runtime-tokio-rustls, chrono, uuid, json), `tokio-postgres`, `deadpool-postgres`, `hyper`, `serde` (derive), `serde_json`, `tokio` (full).
  - Generate `Cargo.lock` once, online, with `cargo generate-lockfile` in a `rust:1.100.0` container.
- [ ] **Step 6: Write `tests/image/crate_coverage.sh IMAGE`.**
  - Inside IMAGE, on a `--network none` container, for every `fixtures/cargo-locks/*.lock`: create a dummy crate whose `Cargo.toml` lists that lock's root package dependencies. Read them from the lock's root package entry, or failing that every top-level package in the lock.
  - Then `cargo build --locked --offline`.
  - Then `cargo new t && cd t && cargo add axum sqlx --features sqlx/postgres && cargo build --offline`.
  - Expected output ends `crate coverage: 12/12 ok`. On failure it names the first lock and crate that failed.
- [ ] **Step 7: Write `images/crates/Dockerfile`.**
  - Stage `rust:1.100.0-slim-bookworm`: `cargo install cargo-local-registry --locked`, then `cargo local-registry --sync <lock> /registry` for each `.lock` and `crates/helpers/Cargo.lock`.
  - Final stage `FROM scratch`, copying `/registry` and `cargo-config.toml`.
- [ ] **Step 8: Build for amd64, and a throwaway test image** `FROM rust:1.100.0-slim-bookworm` + `COPY --from` the registry and config. Run `crate_coverage.sh`. Expected: `crate coverage: 12/12 ok`.
- [ ] **Step 9: Commit** (`feat: offline crate registry from saved r8 lockfiles + helpers`).

---

### Task 4: `r8-scorer-rust` image and an offline scorer

**Files:**
- Create: `images/scorer-rust/Dockerfile`
- Modify: `scorers/r8_scorer.py`: `RUST_IMAGE` default `ghcr.io/abralock/r8-scorer-rust:v1.0.0`; `PG_IMAGE` default `ghcr.io/abralock/r8-postgres:17-alpine` (env `R8_PG_IMAGE`); drop `CARGO_VOLUME`; build the image never, pull only.
- Test: `tests/image/scorer_selftest.sh`

**Interfaces:**
- Consumes: `r8-crates` (Task 3), `r8-tests` (Task 2).
- Produces:
  - `ghcr.io/abralock/r8-scorer-rust:v1.0.0`: Rust 1.100 + registry, `CARGO_HOME=/usr/local/cargo` with `config.toml` from r8-crates, `curl`, no `java` (the build fails if `command -v java`).
  - `python -m scorers.r8_scorer --selftest` works with only pulled images.

- [ ] **Step 1: Write `tests/image/scorer_selftest.sh`.** It runs `python -m scorers.r8_scorer --selftest` with `R8_RUST_IMAGE`/`R8_PG_IMAGE` pointing at the candidate tags. Expected last line: `selftest: ok`.
- [ ] **Step 2: Run it before the change. Expected: FAIL** (image missing).
- [ ] **Step 3: Write the Dockerfile and apply the scorer changes above.** The scorer networks are `docker network create --internal`, so cargo has no route out. That is the "offline" the design means.
- [ ] **Step 4: Build for amd64, retag `postgres:17-alpine` as `r8-postgres:17-alpine`, run the selftest.** Expected: `selftest: ok`, with build/rust_only/own_tests/starts true and crud/permissions/queries false.
- [ ] **Step 5: Commit** (`feat: r8-scorer-rust image; scorer pulls published images and builds offline`).

---

### Task 5: `r8-sandbox` image with `AGENTS.md`

**Files:**
- Create: `images/sandbox/Dockerfile`, `images/sandbox/entrypoint.sh`, `images/sandbox/AGENTS.md`, `images/sandbox/cargo-config.toml` (from r8-crates), `images/sandbox/maven-settings.xml`, `tests/image/sandbox_offline.sh`
- Release asset: `r8-m2-v1.tar.zst` on GitHub release `m2-v1`, made from `~/.cache/ai-model-lifecycle/r8_shogun_rust/m2` (198 MB). Its sha256 is pinned in the Dockerfile as `ARG M2_SHA256`.

**Interfaces:**
- Consumes: `r8-crates`.
- Produces `ghcr.io/abralock/r8-sandbox:v1.0.0`:
  - **User and seeding:** user `agent`; `/opt/r8/seed/` holds `reference/shogun-core/` (upstream at d1881aa, no `.git`), `reference/reference-app/`, `schema.sql` and `AGENTS.md`. The entrypoint copies the seed into `/work` when `/work` is empty (`cp -Rn`), so the harness only provides an empty workspace.
  - **Toolchains:** Java 8 at `/opt/java8`, `mvn` 3.8, PostgreSQL 17 (started when `GATE1_POSTGRES=1`, exactly as `SRC/docker/agent/entrypoint.sh`), and opencode 2.2.5 at `/usr/local/bin/opencode`.
  - **Maven and Cargo:** `/home/agent/.m2/repository` holds the release-asset cache, with `settings.xml` `<offline>true</offline>`. `CARGO_HOME=/home/agent/.cargo`, whose `config.toml` = r8-crates config, and the registry at `/opt/cargo-registry`.
  - **opencode's LiteLLM provider package** is pre-installed so no npm/models.dev fetch happens at run time. Build-time step: run `opencode debug config` as `agent` with a config naming `"npm": "@ai-sdk/openai-compatible"`, online, then keep `~agent/.cache/opencode`.
  - **Env switches handled by the entrypoint:**
    - `R8_CARGO_MIRROR=<url>`: rewrites `config.toml` to `[source.r8-nexus] registry = "sparse+<url>"`, `replace-with = "r8-nexus"`, `offline = false`.
    - `R8_MAVEN_MIRROR=<url>`: settings.xml gets `<mirror>` `*` → url, `offline` false.
  - **Labels:** `r8.opencode.version=2.2.5`, `r8.rust.version=1.100.0`.

- [ ] **Step 1: Write `tests/image/sandbox_offline.sh IMAGE`.** All of it runs on `docker run --network none -e GATE1_POSTGRES=1`. Assertions:
  - `opencode --version` prints `opencode v2.2.5`
  - `/work/AGENTS.md` exists after the entrypoint, and so does `/work/reference/shogun-core/shogun-core-main/pom.xml`
  - `createdb ref` then the reference server command from AGENTS.md logs `Started Jetty Server` within 600 s
  - `cargo new /tmp/t && cd /tmp/t && cargo add axum && cargo build` succeeds
  - `opencode debug config` with `config/opencode.json` (Task 7 file; use a minimal copy here) lists provider `litellm` and makes no network attempt (exit 0 with no `ENOTFOUND`/`fetch failed` in output)
  - `command -v java` is empty unless `JAVA_HOME=/opt/java8` (no system Java 17)

  It prints `sandbox offline: ok`.
- [ ] **Step 2: Run it against `debian:bookworm-slim`. Expected: FAIL.**
- [ ] **Step 3: Create the m2 release asset.**
  - `tar -C ~/.cache/ai-model-lifecycle/r8_shogun_rust -cf - m2 | zstd -19 > /tmp/r8-m2-v1.tar.zst`
  - `gh release create m2-v1 /tmp/r8-m2-v1.tar.zst -R abralock/r8-shogun-rust-airgap -n "Offline Maven cache for the r8 reference app"`
  - Record the sha256.
- [ ] **Step 4: Write `AGENTS.md`.** It must not restate the task. Sections, exact facts:
  - **Offline:** no internet except the model API; crates come from a local registry. List its root crates from `crates/helpers/Cargo.toml` plus the stacks seen: axum, sqlx, tokio-postgres, deadpool-postgres, hyper, bcrypt, serde_json.
  - **Layout:** `reference/shogun-core/` (original library, module `shogun-core-main`), `reference/reference-app/` (see `R8_PATCHES.md`), `schema.sql`, deliverable `rust/`.
  - **Reference server:** `createdb ref`, then in `reference/reference-app`: `JAVA_HOME=/opt/java8 R8_JDBC_URL=jdbc:postgresql://localhost:5432/ref mvn -o -q -DskipTests jetty:run`. Port 8081, demo users `admin/shogun` and `user/shogun`, schema recreated on every start.
  - **Your own database:** `createdb port && psql -d port -f schema.sql`.
  - **Build and test:** `cargo build --release --locked`, `cargo test --release --locked`. The service reads `DATABASE_URL` and `PORT`.
- [ ] **Step 5: Write the Dockerfile and entrypoint.**
  - Base: `debian:bookworm-slim`, Temurin 8 from `eclipse-temurin:8-jdk` copied to `/opt/java8`, apt `maven postgresql-17` (pgdg repo as in SRC).
  - opencode as in SRC with the arch fixed to `linux-x64`, Rust from `rust:1.100.0-slim-bookworm`, the registry from r8-crates.
  - The m2 asset is fetched with `curl -fsSL … | sha256sum -c` against `M2_SHA256`.
  - shogun-core comes from `git clone https://github.com/terrestris/shogun-core && git checkout d1881aa2f2c41d00d308ff7f794c34c76dd5a925 && rm -rf .git`.
  - No Chromium, Node, Java 17 or Claude Code.
- [ ] **Step 6: Build for amd64 and run `sandbox_offline.sh`.** Expected: `sandbox offline: ok`.
  - If the reference server fails offline on a missing artifact: in the Dockerfile, start PostgreSQL plus `mvn jetty:run` once **online** in a build stage (as `SRC/cases/r8_shogun_rust/setup.sh` step 2 does), then copy the resulting `.m2`.
  - Re-run until ok.
- [ ] **Step 7: Commit** (`feat: r8-sandbox image: offline Rust, Java 8 reference server, opencode with LiteLLM provider, AGENTS.md`).

---

### Task 6: `r8-egress` image

**Files:**
- Create: `images/egress/Dockerfile`, `images/egress/entrypoint.sh`, `images/egress/tinyproxy.conf` (from `SRC/docker/egress/tinyproxy.conf`), `tests/image/egress.sh`

**Interfaces:**
- Produces `ghcr.io/abralock/r8-egress:v1.0.0`.
  - Env `R8_ALLOW_HOSTS`: comma-separated hostnames.
  - The entrypoint writes `/etc/tinyproxy/allowlist.txt` as anchored, escaped regexes (`^host\.name$`), then `exec tinyproxy -d`. It listens on 8888.
  - An empty `R8_ALLOW_HOSTS` → exit 64 with `R8_ALLOW_HOSTS is empty`.

- [ ] **Step 1: Write `tests/image/egress.sh IMAGE`.**
  - Start the proxy with `R8_ALLOW_HOSTS=example.com` on a user network.
  - From a curl container: `https://example.com` through the proxy → 200; `https://github.com` → proxy refusal (403/CONNECT refused).
  - With an empty env → exit 64.
- [ ] **Step 2: Run it. Expected: FAIL.**
- [ ] **Step 3: Implement the Dockerfile** (`alpine` + `tinyproxy`) **and the entrypoint.**
- [ ] **Step 4: Build for amd64 and run the test. Expected: PASS.**
- [ ] **Step 5: Commit** (`feat: r8-egress allowlist proxy configured by R8_ALLOW_HOSTS`).

---

### Task 7: Harness: config, attempts, leaderboard, CLI

**Files:**
- Create: `config/opencode.json`, `harness/__init__.py`, `harness/config.py`, `harness/agentic.py` (from `SRC/agentic.py`, trimmed), `harness/leaderboard.py`, `harness/cli.py`, `pyproject.toml` (console script `r8 = harness.cli:main`; deps `pyyaml` only if used), `tests/test_config.py`, `tests/test_leaderboard.py`, `tests/test_agentic.py`, `tests/test_cli.py`, `tests/fixtures/opencode_stream_auth_error.jsonl`, `tests/fixtures/records/*.json`

**Interfaces:**
- Consumes: the image names from Tasks 2–6, and `scorers.r8_scorer.score(output_text, model_slug=...) -> ScoreResult`.
- Produces:
  - **`harness/config.py`:**
    - `load_template(r8_home: Path) -> dict`: `r8_home/"opencode.json"` if present, else `/opt/r8/opencode.json` (baked). Raises `ConfigError(f"{path}: {reason}")`.
    - `validate(template: dict, model_id: str, variant: str | None) -> None`: raises `ConfigError("model 'x' is not in <path> (have: a, b)")` / `ConfigError("variant 'y' is not defined for model 'x' (have: high, medium, low)")`.
    - `render_attempt_config(template: dict, model_id: str, variant: str | None) -> dict`. It keeps only `provider.litellm`. It sets `model = {"providerID": "litellm", "model": model_id}` and the same `agents/title` as SRC. A variant's body goes into `agents.build.request.body`. It adds SRC's `policies` (deny `*`, allow `litellm`), `permissions` (deny `subagent`, `webfetch`, `websearch`), `instructions: ["/gate1/system.md"]`, and `mcp/plugins/lsp/formatter/snapshots/share/update` as in SRC.
    - `litellm_host(template: dict) -> str`: hostname of `provider.litellm.options.baseURL`.
    - `secrets(template: dict) -> list[str]`: literal `apiKey` values (not `{env:…}`), plus `LITELLM_API_KEY` from env if set.
  - **`harness/agentic.py`:**
    - `PROVIDER = "litellm"`.
    - `SYSTEM_NOTE`'s internet sentence becomes: "Internet access: the sandbox reaches only the model API; it has no other internet. Rust crates come from a local registry and Maven artifacts from a local repository, both already in the image."
    - `r8` `task_note`: "crates.io is reachable; nothing else on the internet is" → "crates come from a local registry (see AGENTS.md); there is no internet"; "a few POMs come from Maven Central on the first start" → "everything it needs is in the local Maven repository (use `mvn -o`)".
    - `run_attempt(r8_home: Path, model_id: str, variant: str | None, time_limit_s: int = 28800, rep: int = 0) -> AgenticResult`. Layout:
      - workspace `r8_home/work/<run_id>/ws`
      - control `…/control`, with `opencode.json` = rendered config
      - record `r8_home/runs/<model_id>/<run_id>/<model_id>.r8_shogun_rust.<run_id>[.r<rep>].json`
      - the harvested port next to it as `port.txt`
    - Every line written to disk passes `_redact(line, secrets)`.
    - The egress container gets `R8_ALLOW_HOSTS=litellm_host(...)` (+ mirror hosts).
    - Container, network and egress names include `run_id`.
    - `AgenticResult` keeps SRC's field names, so the leaderboard reads them.
      It gains `mirror: bool` (true when `R8_CARGO_MIRROR` or
      `R8_MAVEN_MIRROR` was set) and `variant: str | None`. The Thinking
      column reads `variant`.
    - Delete the Claude Code backend, OpenRouter, models.yaml, the other cases, `_seed_m2` and the cache checks.
  - **`harness/leaderboard.py`:**
    - `result_label(checks: dict[str, bool], passed: bool) -> str`: `"pass"`; else `"fail: perms"` if `permissions` is false; else `"fail: <short>"` for the first false in check order, with short names `build, rust, tests, starts, auth, crud, perms, queries, db`.
    - `rows(records: list[dict]) -> list[Row]`: group by `(model_name, effort)`, keep `ok` records only.
    - `render(records: list[dict]) -> str`: a markdown table with the Global Constraints columns + footer `one attempt per row · hidden tests v2 (490) · via LiteLLM` (+ ` · Nexus mirror on` if any record has `mirror: true`).
  - **`harness/cli.py`:**
    - `main(argv) -> int` with subcommands `run --model litellm/<id> [--variant V] [--time-limit S] [--attempts N]`, `score <record.json>`, `leaderboard`, `doctor`.
    - `R8_HOME` comes from env (required).
    - `run` = `doctor` checks → lock → attempts → score → rewrite `R8_HOME/LEADERBOARD.md`.
  - **`doctor` checks, each with an exact message:**
    - Docker socket reachable.
    - The `R8_HOME` same-path check. Write `R8_HOME/.r8-home-<uuid>`, then `docker run --rm -v $R8_HOME:/h ghcr.io/abralock/r8-postgres:17-alpine test -f /h/.r8-home-<uuid>`. Non-zero → "R8_HOME must be mounted at the same path on the host (-v /srv/r8:/srv/r8)".
    - The template validates.
    - `R8_TESTS_KEY` decrypts: run `r8-tests --list`, expect `490`.
    - Every image is present or pullable.
- `config/opencode.json` example:
  - Provider `litellm`: `"npm": "@ai-sdk/openai-compatible"`, `options.baseURL = "https://litellm.example.internal/v1"`, `options.apiKey = "sk-REPLACE_ME"`.
  - Models: `claude-fable-5-2`, `claude-opus-5-5`, `claude-sonnet-5-5`, `claude-haiku-5-5`, `gpt-6-sol`, `gpt-6-terra`, `gpt-6-luna`, `gemini-REPLACE_ME`. Each has `name`, `limit {context, output}`, optional `cost {input, output, cache_read, cache_write}`, and `variants`: `high|medium|low` → `{"reasoning_effort": "<v>"}`.
  - Confirm the exact v2 key names with `opencode debug config` inside r8-sandbox (Task 5 Step 1 proves it parses).

- [ ] **Step 1: Write `tests/test_config.py`.**

```python
def test_render_only_litellm_and_denies_others(): ...
    # policies == [{"action":"provider.use","resource":"*","effect":"deny"},
    #              {"action":"provider.use","resource":"litellm","effect":"allow"}]
def test_variant_body(): cfg["agents"]["build"]["request"]["body"] == {"reasoning_effort": "high"}
def test_unknown_model_rejected(): ConfigError message contains "model 'nope' is not in" and "claude-opus-5-5"
def test_unknown_variant_rejected(): message contains "variant 'ultra' is not defined"
def test_litellm_host(): litellm_host(tpl) == "litellm.example.internal"
def test_secrets_literal_and_env(monkeypatch): both "sk-REPLACE_ME" and env value returned; "{env:X}" not returned
def test_r8_home_template_preferred(tmp_path): r8_home/opencode.json wins over the baked one
```

- [ ] **Step 2: Write `tests/test_leaderboard.py`.** It uses `tests/fixtures/records/`: six records copied from SRC with `output_text` emptied. Assertions are the slide-65 values:

```python
def test_result_labels():  # Opus "pass"; Sonnet "fail: crud"; Haiku med "fail: perms"; GLM "fail: perms"
def test_opus_row(): checks "100% (9/9)", hidden "490/490", time "154.0", ttfs "154.0", pass@ "0%","0%","100%", input "64.5M", output "322k", turns 192
def test_sonnet_row(): "78% (7/9)", "483/490", "63.4", ttfs "n/a", pass@ all "0%"
def test_rank_order(): [Opus, Sonnet, Qwen, Haiku medium, Haiku high, GLM]
def test_infra_records_excluded(): a record with ok=False is absent from the table
```

  - Opus's record holds 274-era hidden counts. Patch the fixture's details to `490/490` as slide 65 reports.
  - The Qwen and Haiku-medium fixtures come from the first attempts listed on slide 65.
  - If a fixture differs from slide 65 because of rescoring, set the fixture to the slide's numbers. The test pins the *renderer*, not the history.
- [ ] **Step 3: Write `tests/test_agentic.py` and `tests/test_cli.py`.**

```python
def test_auth_error_is_infra():      # summarize_opencode(fixture auth-error stream) -> res.ok is False, res.error startswith "infra:"
def test_key_redacted_from_record(tmp_path): # stream lines containing "sk-live-abc123..." written via the record writer -> no file under tmp_path contains it
def test_system_note_offline():      # "Maven Central" not in SYSTEM_NOTE; "crates.io" not in task_prompt()
def test_task_prompt_once():         # the r8 task text appears once in system.md; AGENTS.md text does not
def test_names_include_run_id():     # sandbox, network and egress names end with run_id
def test_doctor_detects_path_mismatch(monkeypatch): # fake docker returns 1 for the marker check -> exit 2 + exact message
def test_preflight_requires_key(monkeypatch): # no R8_TESTS_KEY -> `r8 run` exits 2 before any docker run of the sandbox
def test_lock_refuses_second_run(tmp_path): # existing .r8.lock held -> exit 2 with the Global Constraints message
```

- [ ] **Step 4: Run** `python -m pytest tests -v`. Expected: FAIL (modules missing).
- [ ] **Step 5: Implement `config/opencode.json` and `harness/config.py`.** Run `tests/test_config.py`. Expected: PASS.
- [ ] **Step 6: Implement `harness/leaderboard.py`.**
  - Number formats: tokens with `k` below 1M and `M` with one decimal at 1M and above; minutes with one decimal; cost `$x.xx` or `n/a`.
  - Input = `input_tokens + cache_read_tokens + cache_write_tokens`.
  - Pass@T = share of `ok` attempts with `passed and latency_s <= T`.
  - TTFS = mean `latency_s/60` of passing attempts.
  - Run `tests/test_leaderboard.py`. Expected: PASS.
- [ ] **Step 7: Implement `harness/agentic.py` and `harness/cli.py`** as above. Run the whole suite. Expected: PASS.
- [ ] **Step 8: Commit** (`feat: r8 harness for LiteLLM + opencode with slide-65 leaderboard`).

---

### Task 8: `r8-runner` image, README and the full CI pipeline

**Files:**
- Create: `images/runner/Dockerfile`, `.github/workflows/images.yml`, `tests/image/anon_pull.sh`
- Modify: `README.md` (full)

**Interfaces:**
- Consumes: every earlier task.
- Produces:
  - `ghcr.io/abralock/r8-runner:v1.0.0`: `python:3.12-slim` + the docker CLI (static binary, pinned) + `harness`, `scorers`, `cases` + `/opt/r8/opencode.json`.
  - `ENTRYPOINT ["r8"]`.
  - `ghcr.io/abralock/r8-postgres:17-alpine`: a re-tag of `postgres:17-alpine`.

- [ ] **Step 1: Write `.github/workflows/images.yml`** (push to `main` + `workflow_dispatch`, `packages: write`). Jobs in order:
  1. `unit`: `pytest tests` (incl. hygiene).
  2. `crates`: build + push r8-crates; `crate_coverage.sh` against a throwaway Rust image.
  3. `postgres`: pull `postgres:17-alpine` for amd64, push as `r8-postgres:17-alpine`.
  4. `scorer` + `egress`: build, run `scorer_selftest.sh` / `egress.sh`, push.
  5. `sandbox`: build, run `sandbox_offline.sh`, push.
  6. `runner`: build, run `docker run … r8-runner doctor` (expect only the key check to fail, with exact message "R8_TESTS_KEY missing"), push.
  7. `anon-pull`: on a fresh runner with no login, `tests/image/anon_pull.sh` pulls all seven images `--platform linux/amd64` and checks `docker image inspect -f '{{.Architecture}}'` = `amd64`.
- [ ] **Step 2: Write `README.md`.** Sections:
  - What this is (link to slide-65 meaning).
  - Images (table).
  - On the VM:
    - `mkdir -p /srv/r8`, copy `opencode.json` there and set `baseURL` + `sk-…` key + model ids
    - put the age key in a file
    - `docker run --rm -v /var/run/docker.sock:/var/run/docker.sock -v /srv/r8:/srv/r8 -e R8_HOME=/srv/r8 -e R8_TESTS_KEY ghcr.io/abralock/r8-runner:v1.0.0 doctor`, after `export R8_TESTS_KEY="$(cat /srv/r8/tests.key)"` (by name: the key never shows in `ps`; changed in v1.0.1)
    - then `… run --model litellm/claude-opus-5-5 --variant high`
  - Reading `LEADERBOARD.md` (column meanings copied from the spec's "Leaderboard semantics").
  - The Nexus switches.
  - Rescoring (`r8 score`).
  - What's offline and what isn't.
  - Troubleshooting: the doctor messages verbatim.
- [ ] **Step 3: Commit and push. Watch the workflow** (`gh run watch`). Expected: all jobs green.
  - Make any package that `anon-pull` reports private public (owner one-click, as in Task 2 Step 8).
  - Re-run `anon-pull` until green.

---

### Task 9: Local verification (Mac, never committed): 490/490 and a smoke run

**Files:**
- Create: `tools/local_verify.sh`

**Interfaces:**
- Consumes: everything. The Opus record at `SRC/runs/opus-5.5-cc-vs-glm-5.3/agentic/20261120T140449Z/claude-opus-5-5.r8_shogun_rust.20261120T140449Z.json` (read-only).
- `R8_HOME=$HOME/r8-verify`, outside REPO.

- [ ] **Step 1: Write `tools/local_verify.sh rescore`.**
  - Build `r8-crates`, `r8-scorer-rust` and `r8-tests` natively (arm64) from REPO under `:local` tags.
  - Run `python -m scorers.r8_scorer --output-file <port.txt>`, where `port.txt` = the Opus record's `output_text` written to `$R8_HOME/opus-port.txt`.
  - Set `R8_RUST_IMAGE`/`R8_TEST_IMAGE` to the `:local` tags and `R8_TESTS_KEY` from `~/.config/r8-airgap/tests.key`.
  - Expected: `passed: true`, `hidden_passed 490`, `hidden_total 490`, all 9 checks true.
- [ ] **Step 2: Run it.** Expected: as above. If it fails, the port depends on a crate the registry lacks, or the scorer change broke something: fix in Task 3/4 and re-run.
- [ ] **Step 3: Write `tools/local_verify.sh smoke`.**
  - Start `ghcr.io/berriai/litellm:main-stable` on port 4000 with a config mapping `smoke-model` → an OpenRouter cheap model (e.g. `openrouter/qwen/qwen3.8-flash`) and `master_key: sk-smoke-<random>`.
  - The OpenRouter token is read from `SRC/.env` `OPENROUTER_TOKEN` (read only, never copied).
  - Write `$R8_HOME/opencode.json` with `baseURL http://host.docker.internal:4000/v1`, `apiKey sk-smoke-…` and model `smoke-model` with variant `high`.
  - Build native `:local` images for sandbox, egress and runner.
  - Run `r8 run --model litellm/smoke-model --variant high --time-limit 1200`.
- [ ] **Step 4: Run the smoke** (owner approved, about $1–3). Expected:
  - a record under `$R8_HOME/runs/smoke-model/`
  - `ok: true`
  - a scored row in `$R8_HOME/LEADERBOARD.md` (fail is fine)
  - `grep -r "sk-smoke" $R8_HOME/runs` → no matches
  - egress log shows only the LiteLLM host
- [ ] **Step 5: Commit `tools/local_verify.sh` only** (`chore: local verification script (rescore + smoke)`). Push. Report to the owner:
  - the 490/490 result
  - the smoke row
  - the scanner checkpoint outcome from Task 2
  - the exact pull list and VM commands from the README
