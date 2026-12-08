# r8 in the airgapped corporate network: images, harness and scored ranking

Date: 2026-11-30 · Status: draft for approval

## Intent

Rerun the **r8 screening task** (rewrite a slice of shogun-core from Java into
Rust, graded by 490 hidden HTTP + database tests) **inside an airgapped
corporate network**. The models there (Claude incl. Fable 5.2, GPT, Google; Bedrock and others) sit behind a LiteLLM
proxy, reached with `sk-…` keys. The agent is **opencode**, which picks
models and variants from `opencode.json`. The result must be a **scored
ranking with the same columns and meaning as slide 65** of the "Gate 1 Agentic
Results" deck (`r8-ranked`), so corporate results can sit next to the
existing ones.

The only way software enters that network is pulling **public** GitHub repos
and **public** container images. The corporate dev VM runs **x86 (linux/amd64)
Docker**. An internal Nexus mirror for crates and Maven exists. The owner
still wants every dependency **preinstalled in the images**, so that a pull is
enough to run.

## Goals

- A new **public** GitHub repo (my call on the name: `abralock/r8-shogun-rust-airgap`)
  holding everything r8 needs, copied from the existing clone, nothing else.
- Public **linux/amd64** images on `ghcr.io/abralock/…`, built and pushed by
  GitHub Actions in that repo.
- On the corporate VM: `docker pull` the images, set the LiteLLM URL and key,
  run one command per model/variant, and get a `LEADERBOARD.md` row like
  slide 65.
- Fully offline at run time apart from the LiteLLM endpoint: Rust crates,
  Maven artifacts, Java source, reference server, PostgreSQL, opencode's own
  provider packages. All baked in.
- Instructions inside the sandbox workspace (`AGENTS.md`, which opencode
  reads automatically) so the model knows the task, the tools and how to run
  the reference server. Plus a human `README.md` in the repo.

## Non-goals

- No change, branch, commit or push in the existing clone
  (`airgaped-cooperate/ai-model-lifecycle`). It is read-only source material.
- No other cases (r1–r7), no OpenRouter or OpenCode Go routes, no Claude Code
  backend, no MLflow, no deck/report generation beyond the r8 leaderboard.
- No multi-arch images (amd64 only).
- No hand-written reference Rust port.

## Anti-goals (failure even if it "works")

- Hidden tests or their expected answers **readable** in the public repo or
  any public image. Plaintext fixtures must never be committed or pushed.
- The agent able to see the hidden tests, or Java present where check 2
  ("really Rust") runs. That would make a pass mean something different from
  slide 65's.
- Any secret (LiteLLM key, test decryption key) in the repo, an image layer,
  a build log or a run record.
- A run that silently reaches the internet (crates.io, models.dev,
  opencode.ai, npm) and so works at home but fails in the airgap.

## Constraints

- Source of truth to copy from (read-only):
  `/Users/abrahamlock/Developer/Code/cicd/airgaped-cooperate/ai-model-lifecycle/ai-model-lifecycle/`
  - `agentic.py` (harness; `OpencodeBackend`, `opencode_config`, `_setup_r8`,
    snapshots at 1/2/4 h, 8 h cap), `common.py`, `leaderboard.py` (r8 parts),
    `scorers/base.py`, `scorers/r8_scorer.py`, `scorers/fixtures/r8_hidden_tests/`
    (Dockerfile, runner.py, scenarios.py, goldens.json, seed.sql, record.sh,
    reference_check.json), `scorers/fixtures/r8_selftest/`,
    `cases/r8_shogun_rust/` (SPEC.md, prompt.md, schema.sql, setup.sh,
    reference-app/), `cases/sources.py` + the r7 entry of `sources.lock.json`
    (shogun-core pinned at `d1881aa2f2c41d00d308ff7f794c34c76dd5a925`),
    `docker/agent`, `docker/agent-rust`, `docker/r8-score`, `docker/egress`.
    In this repo they became `images/sandbox`, `images/scorer-rust` and
    `images/egress`. The scorer no longer builds `docker/r8-score`; it pulls
    the published `r8-scorer-rust` image (built from `images/scorer-rust`).
  - The finished Maven cache for the reference app exists locally at
    `~/.cache/ai-model-lifecycle/r8_shogun_rust/m2`. It includes three
    libraries only terrestris's Nexus serves.
- Toolchain pins stay as in the original: Rust 1.100.0, opencode 2.2.5,
  PostgreSQL 17, Java 8 + Maven 3.8 for the reference server.
- The existing harness drives Docker itself (`docker run` for the sandbox,
  scorer, test runner and PostgreSQL), passing **host paths** in `-v` mounts.
- The original `docker/agent/Dockerfile` hard-codes an arm64 `JAVA_HOME`. It
  must be amd64 here.
- The local `gh` token lacks `write:packages`, so pushing happens from
  Actions with `GITHUB_TOKEN` (`packages: write`).

## Approaches considered

- **A. Separate images, same split as the original harness (chosen).** The
  sandbox, the Rust-only scorer, the hidden-test runner and the harness are
  separate images. The harness drives Docker on the VM. It keeps slide 65's
  meaning: tests never in the sandbox, check 2 in a Java-free image, same
  snapshots and columns. It costs Docker-socket access for the runner.
- B. One all-in-one image. Simplest to pull, but the agent and the hidden
  tests share a container (separated only by file permissions) and Java sits
  where "really Rust" is checked. Rejected: a pass would no longer be
  comparable.
- C. A new minimal scoring script instead of the harness. Less to port, but
  it loses snapshots, Pass@ columns, tokens/turns and the leaderboard format.
  Rejected.

Hidden-test publication, considered separately: plain public fixtures
(contamination: future models may train on the answers) vs **encrypted
fixtures in a public image (chosen)**.

## The design (decided)

### Images (all `linux/amd64`, public, `ghcr.io/abralock/`)

| Image | Contents | Who runs it |
|---|---|---|
| `r8-sandbox` | Debian bookworm; opencode 2.2.5 with its LiteLLM provider package pre-installed; Rust 1.100 + offline crate registry; Java 8 + Maven 3.8 + the baked m2 cache; shogun-core source at d1881aa (read-only) + the reference app; PostgreSQL 17; `AGENTS.md` | the harness, one container per attempt |
| `r8-scorer-rust` | Rust 1.100 + the **same** offline crate registry, no JVM (build fails if `java` exists) | the scorer: checks 1–4 |
| `r8-tests` | python:3.12-slim + psycopg; hidden tests as **one ASCII-armored age-encrypted file**; entrypoint decrypts into tmpfs with a key from the environment, runs `runner.py` | the scorer: checks 5–9 |
| `r8-egress` | tinyproxy whose allowlist is the LiteLLM host only, set at run time | the harness, the sandbox's only way out |
| `r8-runner` | Python harness (agentic.py adapted, scorer, leaderboard) + docker CLI | the person on the VM |
| `r8-postgres` | `postgres:17-alpine` with Alpine's security fixes and `su-exec` instead of `gosu` (v1.2.0+; a plain re-tag up to v1.1.0), so every pull comes from one registry | the scorer |

The images are kept separate so that a scanner block on one (most likely
`r8-tests`) leaves the rest usable and is easy to spot.

### Offline dependencies

- **Crates:** a local registry baked into both `r8-sandbox` and
  `r8-scorer-rust`, with cargo's `crates-io` source replaced by it. Contents:
  the union of every crate in the `Cargo.lock` of the earlier r8 runs (the
  run records under `runs/*/agentic/*/*.r8_shogun_rust.*.json` contain them;
  the stacks seen are axum + sqlx + bcrypt + serde_json, and tokio-postgres +
  deadpool-postgres + hyper) plus their full dependency closure, plus common
  helpers (chrono, uuid, thiserror, anyhow, tracing, tracing-subscriber,
  tower, tower-http, base64, regex, once_cell, serde_with, async-trait,
  argon2/bcrypt alternatives, reqwest for the agent's own tests). It must be
  a real registry (index + .crate files), not a single `cargo vendor` tree,
  so `cargo add` and fresh lockfiles resolve offline. Exact crate list and
  tooling: builder's call. Requirement: every saved r8 port builds offline
  with `--locked`.
- **Maven:** the reference app's m2 cache baked into `r8-sandbox`, Maven in
  offline mode (`-o` / `settings.xml` `<offline>true</offline>`).
- **opencode:** its provider package (`@ai-sdk/openai-compatible` or whatever
  2.2.5 needs for an OpenAI-compatible provider) pre-installed in its cache.
  No models.dev fetch, no autoupdate, no LSP download.
- **Optional Nexus switch:** `R8_CARGO_MIRROR=<nexus crates URL>` and
  `R8_MAVEN_MIRROR=<nexus maven URL>`. When set, they replace the offline
  sources and are added to the egress allowlist. Off by default. A run made
  with the switch on is never ranked: it is listed in the leaderboard's
  separate "Non-standard runs" table, because the agent's crate choice was no
  longer bounded. With `R8_CARGO_MIRROR` the scorer first runs
  `cargo fetch --locked` against the mirror (fetch only, on a network with a
  route out), then builds and tests offline on its internal network from that
  registry cache (v1.0.1).

### LiteLLM / opencode

- The opencode provider id is `litellm`, OpenAI-compatible. **The owner puts
  the LiteLLM `baseURL` and the `sk-…` key straight into
  `/srv/r8/opencode.json`** on the VM. The company handles the network path to
  LiteLLM, so there is no CA or proxy work in scope. As a convenience,
  `apiKey: "{env:LITELLM_API_KEY}"` also works.
- The policy denies every other provider, as `opencode_config` does today for
  `opencode-go`.
- The egress allowlist is derived from that `baseURL`'s host, so the sandbox
  reaches LiteLLM and nothing else.
- The key is in the per-attempt config the sandbox reads. The runner never
  copies that config or the key into run records or logs; it redacts any
  `sk-…` string it writes.
- **Models (owner's list): every Claude model including Fable 5.2, plus GPT
  and Google models, all behind the same LiteLLM.** The example template has
  entries for:
  - Claude Fable 5.2, Opus 5.5, Sonnet 5.5 and Haiku 5.5
  - GPT (gpt-6-sol / -terra / -luna)
  - a Gemini placeholder

  Each has `high` / `medium` / `low` variants. The model ids are placeholders
  for whatever names the corporate LiteLLM uses; the owner renames them on
  the VM.
- The models and variants live in an `opencode.json` template. An example
  ships in the repo (`config/opencode.json`, also baked into `r8-runner`), and
  the runner **prefers `/srv/r8/opencode.json`** when present. So adding or
  changing a model on the VM needs no rebuild and no new pull.
- Variants send `reasoning_effort` (`high`, `medium`, `low`) by default.
  LiteLLM translates that for Bedrock Claude (thinking) and passes it through
  to other models. The template can override the body per variant, e.g.
  Anthropic `thinking.budget_tokens`, if the corporate LiteLLM needs it.
  This is opencode's equivalent of slide 65's Claude Code `--effort`. Each Bedrock model exposed by LiteLLM gets an
  entry with display name, context/output limits, optional `cost` fields and
  thinking **variants** (e.g. `high`, `medium`). The harness renders the
  per-attempt config from that template, keeping today's restrictions (no
  subagent/webfetch/websearch, no MCP, plugins, LSP, formatter, snapshots or
  share).
- A run is selected as `--model litellm/<model-id> --variant <name>`. The
  leaderboard's Model and Thinking columns come from those.
- Cost column: from opencode's per-step cost when `cost` is filled in the
  template, else `n/a`.

### Hidden tests encryption

- Locally, on the owner's Mac: copy `r8_hidden_tests/` from the clone, tar
  it, encrypt it with an age key, and commit **only the ciphertext**
  (`fixtures/r8_hidden_tests.tar.age`). The plaintext directory is gitignored
  in the new repo and never pushed.
- The decryption key never goes in the repo, the images or Actions. The owner
  carries it into the corporate network and passes it at run time
  (`R8_TESTS_KEY`, or a key file mounted read-only). The `r8-tests`
  entrypoint decrypts into a tmpfs inside its own container. The sandbox
  never receives the key.
- `r8_selftest` (a stub service) stays plaintext, so the scoring pipeline can
  be checked without the key.

### Running on the VM

- One host directory, e.g. `/srv/r8`, mounted into the runner **at the same
  path** with the Docker socket, so the `-v` paths the harness passes to
  `docker run` exist on the host:
  `docker run --rm -v /var/run/docker.sock:/var/run/docker.sock -v /srv/r8:/srv/r8 -e R8_HOME=/srv/r8 -e R8_TESTS_KEY ghcr.io/abralock/r8-runner:<tag> run --model litellm/<id> --variant high`
  (the LiteLLM URL and key come from `/srv/r8/opencode.json`)
- Output: `/srv/r8/runs/<model>/<timestamp>/` with the run record, the
  harvested port and the score; `/srv/r8/LEADERBOARD.md` regenerated with
  slide 65's columns: Rank, Model, Thinking, Result, Checks passed, Hidden
  tests, Time, TTFS, Pass@1h/2h/4h, Input, Output, Turns, Cost.
- Same rules as slide 65: 8-hour cap not told to the agent, snapshots scored
  at 1/2/4 h, pass = all 9 checks.

### Leaderboard semantics (from slide 65's speaker notes; the existing
`leaderboard.py` has no renderer that matches, so a new r8 renderer is written)

- **Rank order:** passed first, then share of the 9 checks passed, then hidden
  tests passed, then time, then cost.
- **Result:** `pass`, or `fail: <check>`. When permissions failed it names
  `perms`; otherwise it names the first failed check in check order (this
  reproduces every row on slide 65: Sonnet/Qwen `crud`, Haiku/GLM `perms`).
- **Checks passed:** `78% (7/9)`. **Hidden tests:** `483/490`.
- **Time:** the attempt's wall time in minutes, until the agent stopped by
  itself (or the cap).
- **TTFS:** the mean wall time of the *passing* attempts of that row, `n/a`
  without a pass. **Pass@T** (T = 1, 2, 4 h): the share of attempts that
  passed **and finished** within T, using the finish time, not the snapshots.
  So Opus on slide 65 is 0% / 0% / 100% even though its 1 h snapshot passed.
  The snapshot scores are kept in the run record and shown in a separate
  "snapshots" line, not in Pass@.
- **Input:** fresh input + cache reads + cache writes. **Output**, **Turns**
  and **Cost** come from opencode's stream, as `summarize_opencode` does today.
- The footer reads: "one attempt per row · hidden tests v2 (490) · via LiteLLM
  → Bedrock".
- **Only slide-65 rules are ranked** (v1.0.1): rows group by (model, thinking,
  time limit, mirror). Attempts with a cap other than 28800 s (test runs) or
  with a mirror switch go in a second, unranked table, "Non-standard runs
  (time limit or mirror differs from the slide-65 rules)", whose rows show
  the cap in minutes and the mirror flag.
- **Corporate rows only.** The slide-65 run records are not shipped (they
  contain Opus's full port). The owner puts the two tables side by side.

### Instructions for the model (`AGENTS.md` in `/work`)

The task goes to the model **once**, the way it does today:
`/gate1/system.md` = `SYSTEM_NOTE` + "# The task" + `task_prompt()` (prompt.md
with r8's `task_note`), loaded by opencode as `instructions`, with the same
`/goal` on stdin. Only the sentences that are false in the airgap change:

- SYSTEM_NOTE's "reaches … Maven Central, npm"
- task_note's "crates.io is reachable" and "a few POMs come from Maven Central"

They become the offline wording. Everything else in the task text stays
word for word.

`/work/AGENTS.md` does **not** repeat the task. It is the "how to work in this
image" sheet the owner asked for:

- it is offline, and the list of baked crates
- where the Java source and reference app are
- the exact command to start the reference server on the local PostgreSQL
- how to build and test
- where `rust/` goes

The builder checks that opencode still reads `/work/AGENTS.md` with
`OPENCODE_DISABLE_PROJECT_CONFIG=1`. If it does not, the same text is
appended to `system.md` under "# This environment".

### Build and publish

- The GitHub Actions workflow runs on `ubuntu-latest` (x86, native, no
  emulation): build all images, run the checks below, push to ghcr.io with
  `GITHUB_TOKEN`, tag as `<version>` + `sha-<short>`.
- The images must be anonymously pullable (package visibility public),
  verified by a logged-out `docker pull`.
- **Order:** `r8-tests` is published first, so the owner can test the
  corporate scanner with a pull before the rest is built.

### Done means (verified outside the corporate network)

"Offline" below means an internal Docker network with no route out (the
scorer's PostgreSQL still needs a network), not `--network none`.

Saved model ports **never go in the public repo**: Opus's is a full
solution. Only their `Cargo.lock` files are published, as crate-coverage
fixtures (they list dependencies, not code).

In CI (Actions, native amd64, no key):

1. An anonymous `docker pull` of every image works, and each image is linux/amd64.
2. Crate coverage: for every saved `Cargo.lock`, a dummy crate with that
   lockfile's dependencies builds `--locked` and offline in both
   `r8-scorer-rust` and `r8-sandbox`.
3. Inside `r8-sandbox`, offline: the reference server starts on the local
   PostgreSQL, and `cargo add axum` + `cargo build` succeed.
4. The scorer selftest passes (stub service, plaintext selftest fixtures).

On the owner's Mac, with the key and the saved ports kept local. The same
Dockerfiles are built natively for arm64, because amd64 emulation would
break the 60 s start limit and the build timeouts:

5. Opus 5.5 high's saved port re-scores **490/490, 9/9** through
   `r8-scorer-rust` + `r8-tests`, offline.
6. `r8-tests` without the key fails clearly ("R8_TESTS_KEY missing"). With a
   wrong key it fails clearly too. No plaintext appears in any image layer.
   Check with a `docker save` + grep for a known scenario name.
7. **Smoke run (owner approved, roughly $1–3):** a local LiteLLM container in
   front of OpenRouter (the owner's `OPENROUTER_TOKEN`), with an `sk-…` key
   set in `/srv/r8/opencode.json`, exactly as on the VM. One attempt through
   `r8-runner` with a cheap model, `high` variant, the cap shortened to 20
   minutes for this test only. It must produce a run record, a scored row in
   `LEADERBOARD.md` (a fail is fine) and no key in any output file.

## Left to the builder

- The repo layout, and how much of `agentic.py`/`leaderboard.py` to trim
  versus keep. The rule: r8 + opencode behaviour unchanged except provider
  and paths.
- Registry tooling for crates, and the exact helper-crate list.
- Whether the Maven cache is rebuilt in Actions (via `setup.sh` steps,
  reaching terrestris Nexus) or uploaded once from the local cache. Pick
  whichever gives a reproducible build, and record it in the README.
- Whether shogun-core is fetched from upstream terrestris at `d1881aa` or
  from the fork. Upstream if the commit exists there.
- age key handling details (key file vs env var), and the exact opencode
  2.2.5 config keys for a custom provider and variants. Verify with
  `opencode debug config`.
- Image size trimming (drop Chromium, Node and Java 17 if nothing r8 uses
  needs them).

## Addendum, v1.1.0 (2026-12-03): source-only sandbox

The corporate image scanner accepted every v1.0.1 image except
`r8-sandbox`. A Trivy comparison showed why: the Debian OS findings of the
sandbox (308 high / 5 critical) match those of `r8-scorer-rust`, which
passed, but the sandbox also carried the reference app's 2017-era Maven
cache (631 Java archives; 103 high / 32 critical findings: log4j 1.2,
jackson-databind 2.9, commons-collections 3.2.1, h2 1.4, Spring 4.3, …).
Upgrading those libraries would change the behaviour the 490 hidden tests
pin, so the owner chose to drop the runnable reference instead:

- `r8-sandbox:v1.1.0` has the shogun-core and reference-app **source** but no
  JVM, Maven, `~/.m2` or any `.jar/.war/.ear/.class` (the build and the image
  test fail if one appears), and runs `apt-get upgrade` for Debian's fixable
  findings. It is labelled `r8.java.reference=none`.
- The runner reads the label. For a source-only sandbox it drops the "you
  can run the original" sentences from the prompt (AGENTS.md likewise),
  ignores `R8_MAVEN_MIRROR`, and records `"java_reference": "source-only"`.
- The leaderboard marks such rows with † and a note, and never merges them
  with runnable-reference rows. Hidden tests, checks and the 8 h rules are
  unchanged. Slide 65's agents could run the original (Opus 5.5 did), so †
  rows are a slightly harder version of the same task.
- `R8_SANDBOX_IMAGE=ghcr.io/abralock/r8-sandbox:v1.0.1` restores the runnable
  reference if the jars are ever allowed.

Correction to the mirror section above: with `R8_CARGO_MIRROR` the scorer's
`cargo fetch` runs in the port's directory with a route out and honours a
model-written `.cargo/config.toml`, so model-controlled code can run there.
This is unfixed; the README tells owners not to set the switch.

## Addendum, v1.2.0 (2026-12-08): vulnerability gate and hardened images

- Every image is scanned (Trivy) before it is pushed; a HIGH or CRITICAL
  finding with a fix available fails the build. A weekly job re-scans the
  released images. See docs/vulnerability-policy.md.
- Hardened: OS security updates in every image; egress on Alpine 3.24;
  runner's docker CLI 29.10.1; r8-postgres built (su-exec instead of gosu).
- r8-postgres release tags carry the release (`17-alpine-v1.2.0`), so no
  release tag ever moves; `17-alpine` stays the v1.1.0 image.
- Same benchmark: same hidden tests, same source-only sandbox (†).

## Addendum, v1.3.0 (2026-12-08): modernised runnable original

- v1.2.0's `r8-sandbox-java` (the original on Java 8 with patched libraries,
  13 accepted exceptions) was blocked by a corporate scanner (8 critical CVEs
  fixed only in Spring 7 / Spring Security 7 / Jetty 12).
- v1.3.0's `r8-sandbox-java` runs a modernised copy of shogun-core and the
  reference app (Java 21, Spring 7.0.11, Security 7.0.9, Hibernate 7.2,
  Jetty 12.1; images/sandbox-java/modern) via `r8-reference-app`, label
  `r8.java.reference=modern`, with no exceptions. It passes all 490 hidden
  tests. The agent reads and ports the original source, unchanged.
