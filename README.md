# r8 shogun Rust airgap

This repo lets you rerun **r8** inside the airgapped corporate network and get
a ranking with the same columns and the same meaning as **slide 65** of the
"Gate 1 Agentic Results" deck (`r8-ranked`). Corporate results can then sit
next to the slide's table.

r8 is a screening task. A model, driven by the **opencode** agent, rewrites a
slice of **shogun-core** (a Java/Spring library, pinned at commit `d1881aa`)
as a Rust web service. The port is then graded by **490 hidden HTTP and
database tests** that the model never sees. A run passes only when all nine
checks pass:

| Check | What it means |
|---|---|
| `build` | `cargo build --release --locked` succeeds, offline |
| `rust_only` | it builds, and the delivered code is really Rust (no Java, no JVM) |
| `own_tests` | the port's own `cargo test` passes |
| `starts` | the service answers HTTP within 60 s of starting |
| `auth`, `crud`, `permissions`, `queries` | every hidden HTTP test in that group passes |
| `database` | every hidden test that checks the database state afterwards passes |

On the VM the models are reached through your **LiteLLM** proxy with an
`sk-…` key: Claude (Fable, Opus, Sonnet, Haiku), GPT, Gemini, or any internal
model that LiteLLM serves. The same rules as slide 65 apply. The agent has an
8-hour cap and is never told about it. Its work is also scored at 1, 2 and 4
hours. Pass means all nine checks.

The design and its reasoning are in [docs/design.md](docs/design.md).

## The images

All images are public and `linux/amd64` only. GitHub Actions builds each one
on native amd64, tests it, and only then pushes it
([.github/workflows/images.yml](.github/workflows/images.yml); r8-tests:
[tests-image.yml](.github/workflows/tests-image.yml)).

- **`v1.3.0`** (r8-postgres: `17-alpine-v1.3.0`) is the release. It is published
  only when the git tag `v1.3.0` is pushed, so its digests do not change
  afterwards. If your scanner approves images by digest, approve these.
- **What changed in v1.3.0: the runnable Java sandbox is modernised.**
  `r8-sandbox-java` now runs the original built on Java 21, Spring 7,
  Hibernate 7 and Jetty 12, started with `r8-reference-app`. It passes all 490
  hidden tests and needs no vulnerability exceptions (v1.2.0's Java 8 build was
  blocked by a corporate scanner). The agent still reads the original source.
  See [docs/sandbox-java.md](docs/sandbox-java.md).
- **What changed in v1.2.0: every image passes a vulnerability gate.** Same
  benchmark and same hidden tests as v1.1.0, but each image is scanned before
  it is published and rebuilt with current security fixes (see
  [Vulnerability gate](#vulnerability-gate)). r8-postgres now has a
  release-specific tag, `17-alpine-v1.2.0`; `17-alpine` stays the v1.1.0 one.
  New, optional: `r8-sandbox-java`, a sandbox in which the agent can run the
  original Java app as on slide 65 (patched libraries; it passes all 490
  hidden tests). See [docs/sandbox-java.md](docs/sandbox-java.md).
- **What changed in v1.1.0: the sandbox is source-only.** It still has the
  original shogun-core Java source and the reference app's source for the
  agent to read, but no Java runtime, no Maven and no jar files. Up to v1.0.1
  the sandbox also carried Java 8, Maven and the reference app's 567-jar Maven
  cache, so the agent could run the original server and compare. Those
  2017-era jars (log4j 1.2, jackson-databind 2.9, commons-collections 3.2.1,
  h2 1.4, …) are what corporate image scanners reject. See
  [Source-only sandbox](#source-only-sandbox-v110).
- `v1.2.0`, `v1.1.0`, `v1.0.1` and `v1.0.0` stay published. Use `v1.3.0`.
- **`sha-<7-char commit>`** and **`main`** come from every push to main. They
  are for testing, not for the VM.

| Image | What is in it | Who runs it |
|---|---|---|
| `ghcr.io/abralock/r8-runner:v1.3.0` | The `r8` command: Python harness, scorer, leaderboard, the example `opencode.json`, and the docker CLI | You |
| `ghcr.io/abralock/r8-sandbox:v1.3.0` | Where the agent works. opencode 2.2.5, Rust 1.100.0 with an offline crate registry, the shogun-core source, PostgreSQL 17, and `AGENTS.md` | The runner, one container per attempt |
| `ghcr.io/abralock/r8-egress:v1.3.0` | A small allowlist proxy. It is the sandbox's only way out, and only to the LiteLLM host | The runner, one per attempt |
| `ghcr.io/abralock/r8-scorer-rust:v1.3.0` | Rust 1.100.0 and the same offline crate registry. No JVM, so the "really Rust" check means something | The scorer (checks 1–4) |
| `ghcr.io/abralock/r8-tests:v1.3.0` | The hidden tests, as one age-encrypted file, and their runner. They are decrypted in memory, with your key, at run time | The scorer (checks 5–9) |
| `ghcr.io/abralock/r8-postgres:17-alpine-v1.3.0` | `postgres:17-alpine` (amd64) with Alpine's security fixes and `su-exec` in place of `gosu` (built from [images/postgres](images/postgres/Dockerfile)) | The scorer |
| `ghcr.io/abralock/r8-sandbox-java:v1.3.0` | **Optional.** The sandbox plus a runnable original: the reference app built on Java 21 / Spring 7 / Hibernate 7 / Jetty 12, started with `r8-reference-app` (passes all 490 hidden tests; no vulnerability exceptions). Select it with `-e R8_SANDBOX_IMAGE=ghcr.io/abralock/r8-sandbox-java:v1.3.0`; rows then carry no †. See [docs/sandbox-java.md](docs/sandbox-java.md) | The runner, instead of r8-sandbox |
| `ghcr.io/abralock/r8-crates:v1.3.0` | The offline crate registry, on its own. Only used to build the sandbox and scorer images; you do not need it on the VM | CI |

The images are kept separate on purpose. If a scanner blocks one of them
(most likely `r8-tests`, because it holds an encrypted blob), the rest still
work, and it is easy to see which one was blocked.

### Vulnerability gate

Every image is scanned with Trivy after its tests and **before it is pushed**.
A HIGH or CRITICAL vulnerability that already has a fix fails the build, so
nothing fixable reaches ghcr.io or Harbor. Each build uploads the scan report
and an SBOM (the list of every package) as a workflow artifact, and a weekly
job re-scans the released images so we know when a rebuild is due. Details:
[docs/vulnerability-policy.md](docs/vulnerability-policy.md).

## On the VM

You need Docker on an x86 (amd64) Linux VM, a LiteLLM URL with an `sk-…` key,
and the hidden-test key file, which you carry in yourself (see
[The hidden tests and their key](#the-hidden-tests-and-their-key)).

**1. Pull the images.** This is the only step that needs a registry.

```sh
for i in r8-runner:v1.3.0 r8-sandbox:v1.3.0 r8-egress:v1.3.0 r8-scorer-rust:v1.3.0 \
         r8-tests:v1.3.0 r8-postgres:17-alpine-v1.3.0; do
  docker pull --platform linux/amd64 ghcr.io/abralock/$i
done
```

**2. Make the r8 home directory.** Everything r8 reads and writes lives
here.

```sh
sudo mkdir -p /srv/r8 && sudo chown "$USER" /srv/r8
```

**3. Put your LiteLLM settings in `/srv/r8/opencode.json`.** Start from the
example in this repo ([config/opencode.json](config/opencode.json)), or copy
it out of the runner image:

```sh
docker run --rm --entrypoint cat ghcr.io/abralock/r8-runner:v1.3.0 /opt/r8/opencode.json > /srv/r8/opencode.json
chmod 600 /srv/r8/opencode.json
```

Then edit three things under `providers.litellm`:

- `settings.baseURL`: your LiteLLM URL, for example `https://litellm.corp.example/v1`
- `settings.apiKey`: your key, for example `sk-xxxx`. You can also write
  `"{env:LITELLM_API_KEY}"` and pass `-e LITELLM_API_KEY` to the runner.
- `models`: the model ids. **Each id must be exactly the model name LiteLLM
  serves.** The example's ids (`claude-opus-5-5`, `gpt-6-sol`,
  `gemini-REPLACE_ME`, …) are placeholders, so rename them to match your
  LiteLLM. See [Add your own model](#add-your-own-model).

The runner always prefers `/srv/r8/opencode.json`. The copy baked into the
image is only an example. Changing a model never needs a rebuild or a new
pull.

**4. Put the hidden-test key in a file only you can read.**

```sh
cp tests.key /srv/r8/tests.key      # the age key file you brought in
chmod 600 /srv/r8/tests.key
```

**5. Check everything with `doctor`.**

```sh
export R8_TESTS_KEY="$(cat /srv/r8/tests.key)"
docker run --rm -v /var/run/docker.sock:/var/run/docker.sock \
  -v /srv/r8:/srv/r8 -e R8_HOME=/srv/r8 \
  -e R8_TESTS_KEY \
  ghcr.io/abralock/r8-runner:v1.3.0 doctor
```

`-e R8_TESTS_KEY` with no `=` passes the variable by name from your shell, so
the key never appears on a command line (where `ps` would show it to every
user of the VM). Every command below assumes this `export` in the same shell.

It should end with `doctor: ok`. Every line it can print is explained under
[Troubleshooting](#troubleshooting).

The two `-v` options matter. The runner starts the other containers through
the host's Docker socket, and it passes them **host paths**. So `/srv/r8`
must be mounted at the **same path** inside the runner (`-v /srv/r8:/srv/r8`,
not `-v /srv/r8:/data`). doctor checks this.

**6. Run a model.**

```sh
export R8_TESTS_KEY="$(cat /srv/r8/tests.key)"     # if this is a new shell
docker run -d --name r8-opus-high \
  -v /var/run/docker.sock:/var/run/docker.sock \
  -v /srv/r8:/srv/r8 -e R8_HOME=/srv/r8 \
  -e R8_TESTS_KEY \
  ghcr.io/abralock/r8-runner:v1.3.0 run --model litellm/claude-opus-5-5 --variant high
docker logs -f r8-opus-high          # Ctrl-C stops following, not the run
```

An attempt can take up to 8 hours, plus scoring, so `-d` (in the background)
is usually what you want. When it is done, remove the stopped container with
`docker rm r8-opus-high`. To run in the foreground instead, use
`--rm --name r8-opus-high` in place of `-d --name r8-opus-high`.

`run` does the doctor's checks first and stops before spending anything if
one fails. Other options:

- `--attempts N`: N attempts in a row. They share one leaderboard row.
- `--time-limit SECONDS`: the cap, 28800 (8 h) by default. Keep the default
  for results comparable with slide 65. Any other cap is a test run: it is
  never ranked, and `LEADERBOARD.md` lists it in a separate table,
  *Non-standard runs*, below the ranked one (see
  [Reading LEADERBOARD.md](#reading-leaderboardmd)).

**Do test runs in their own `R8_HOME`.** A quick check of the setup (for
example `--time-limit 1200`, 20 minutes) belongs in a separate directory, such
as `/srv/r8-smoke`, so the real leaderboard stays clean:

```sh
sudo mkdir -p /srv/r8-smoke && sudo chown "$USER" /srv/r8-smoke
cp /srv/r8/opencode.json /srv/r8-smoke/ && chmod 600 /srv/r8-smoke/opencode.json
docker run --rm --name r8-smoke \
  -v /var/run/docker.sock:/var/run/docker.sock \
  -v /srv/r8-smoke:/srv/r8-smoke -e R8_HOME=/srv/r8-smoke \
  -e R8_TESTS_KEY \
  ghcr.io/abralock/r8-runner:v1.3.0 run --model litellm/claude-opus-5-5 --variant high --time-limit 1200
```

Only one run at a time can use a given `R8_HOME`. A second one stops with
`another r8 run holds R8_HOME/.r8.lock`. To run two models side by side, give
each its own directory (for example `/srv/r8-a` and `/srv/r8-b`, each mounted
at its own path, each with its own `opencode.json`). Their containers and
networks never share a name, even when both start in the same second, and
each run removes only what it created itself.

**What you get in `/srv/r8`:**

- `LEADERBOARD.md`: the ranking, rewritten after every run
- `runs/<model>/<run_id>/`:
  - the run record, `<model>.r8_shogun_rust.<run_id>.json`
  - the agent's event stream, `….stream.jsonl`
  - the harvested Rust port, `port.txt`
- `work/`: per-attempt scratch space, cleaned up after each attempt

Your `sk-…` key is removed from every record, stream, leaderboard and
console line r8 writes. The per-attempt config that holds it (under `work/`)
is readable only by the sandbox's `agent` user (mode 0400 in a 0700
directory), and it is deleted when the attempt ends. The runner runs as root,
but what it writes in `/srv/r8` is given the owner of `/srv/r8`, so you can
read, move and delete it without `sudo`.

## Source-only sandbox (v1.1.0)

The agent gets the original Java code to read, in `/work/reference/`, but
nothing that can run it: there is no `java`, no `mvn` and no `.jar`, `.war`
or `.class` file anywhere in `r8-sandbox` v1.1.0 or later (the image test checks
this). The image carries the label `r8.java.reference=none`, and the runner
reads it:

- the task prompt and `AGENTS.md` say the original cannot be run here and
  point at its source instead (the REST controllers, permission evaluators,
  entities and the reference app's Spring wiring);
- the run record has `"java_reference": "source-only"`;
- `LEADERBOARD.md` marks the row's model with **†** and adds a note under the
  tables. A source-only row is never merged with a row from a sandbox that
  could run the original.

Everything else is unchanged: the same 490 hidden tests, the same nine
checks, the same 8-hour rules, and the scorer never used Java anyway.

**Is it still comparable with slide 65?** Mostly, with one difference to
keep in mind. Slide 65's agents could start the original server and compare
answers. In their saved transcripts, Opus 5.5 did so (`mvn jetty:run`),
while Sonnet 5.5 mostly read the source. So a source-only run is a slightly
harder version of the same task, mainly for models that like to test against
the reference. Put corporate rows next to slide 65's with the † in mind.

If your security team later allows the old jars, set
`-e R8_SANDBOX_IMAGE=ghcr.io/abralock/r8-sandbox:v1.0.1` on the runner: it
detects that this sandbox can run the original, gives the full slide-65
prompt, and the rows have no †.

## Choosing a thinking level (variants)

A model can define named **variants** in `opencode.json`. You pick one with
`--variant`:

```sh
… run --model litellm/claude-opus-5-5 --variant high
… run --model litellm/gpt-6-sol --variant medium
… run --model litellm/internal-coder          # no --variant: the model's default
```

- The example gives every model `high`, `medium` and `low`. Each sends
  `reasoning_effort` with that value. LiteLLM translates this for Bedrock
  Claude (extended thinking) and passes it on to other providers. It is
  opencode's equivalent of slide 65's Claude Code `--effort`.
- Inside the sandbox, the runner hands this to opencode as
  `--model litellm/<id>#<variant>`. You never type that form yourself.
- The variant name goes into the leaderboard's **Thinking** column. Without
  `--variant`, Thinking shows `default`.
- An unknown variant stops the run before anything starts:
  `variant 'ultra' is not defined for model 'claude-opus-5-5' (have: high, medium, low)`.

## Add your own model

Edit `/srv/r8/opencode.json` and add an entry under
`providers.litellm.models`. No rebuild or new pull is needed. The key is the
model id, and it **must equal the model name in LiteLLM**. Everything inside
it is optional except `name`:

- `name`: the label shown in the leaderboard's Model column
- `limit`: the context window and the maximum output, in tokens. Set it, so
  opencode knows the model's real context size.
- `cost`: prices in **USD per 1 million tokens**. Without it, the Cost column
  shows `n/a`.
- `variants`: thinking levels. Without them, run with no `--variant`, and
  Thinking shows `default`.

This is the exact shape opencode 2.2.5 reads, the same as
[config/opencode.json](config/opencode.json). Here the file has one internal
model added (`internal-coder-v3`) next to an example model:

```json
{
  "$schema": "https://opencode.ai/config.json",
  "providers": {
    "litellm": {
      "name": "LiteLLM",
      "package": "aisdk:@ai-sdk/openai-compatible",
      "settings": {
        "baseURL": "https://litellm.corp.example/v1",
        "apiKey": "sk-xxxx"
      },
      "models": {
        "claude-opus-5-5": {
          "name": "Claude Opus 5.5",
          "limit": { "context": 200000, "output": 64000 },
          "cost": [ { "input": 4.0, "output": 20.0, "cache": { "read": 0.2, "write": 5.0 } } ],
          "variants": [
            { "id": "high",   "body": { "reasoning_effort": "high" } },
            { "id": "medium", "body": { "reasoning_effort": "medium" } },
            { "id": "low",    "body": { "reasoning_effort": "low" } }
          ]
        },
        "internal-coder-v3": {
          "name": "Internal Coder v3",
          "limit": { "context": 128000, "output": 16000 },
          "cost": [ { "input": 1.0, "output": 3.0, "cache": { "read": 0.1, "write": 1.25 } } ],
          "variants": [
            { "id": "high", "body": { "reasoning_effort": "high" } }
          ]
        }
      }
    }
  }
}
```

Run it with `--model litellm/internal-coder-v3 --variant high`. The smallest
entry that works is `"my-model": { "name": "My model" }`, run with
`--model litellm/my-model` and no `--variant`.

Notes:

- A variant's `body` is merged into each request. If your LiteLLM needs
  something other than `reasoning_effort` for a model, put that there, for
  example `{ "id": "high", "body": { "thinking": { "type": "enabled", "budget_tokens": 32000 } } }`.
- Only `providers.litellm` is used. The runner writes a fresh config for
  each attempt with only that provider and only the chosen model. It also
  denies every other provider and the web, web-search and sub-agent tools.
- Keep `package` as `aisdk:@ai-sdk/openai-compatible`. That provider is built
  into opencode 2.2.5, so nothing is downloaded.
- The older shape (`provider` / `npm` / `options`, with variants as a map such
  as `{ "high": { "reasoning_effort": "high" } }`) is also accepted.

## Reading LEADERBOARD.md

There is one row per model and thinking level. The columns, in order, are
`Rank | Model | Thinking | Result | Checks passed | Hidden tests | Time (min) | TTFS (min) | Pass@ 1h | Pass@ 2h | Pass@ 4h | Input | Output | Turns | Cost`.
These are the rules from slide 65's speaker notes:

- **Rank:** passed first, then the share of the 9 checks passed, then hidden
  tests passed, then time, then cost.
- **Model / Thinking:** the model's `name` from `opencode.json`, and the
  variant (`default` when none was given).
- **Result:** `pass`, or `fail: <check>`. If permissions failed, it names
  `perms`. Otherwise it names the first failed check in check order, for
  example `fail: crud` or `fail: build`. (`perms` is named only when the
  service started, so the hidden tests actually ran.)
- **Checks passed:** for example `78% (7/9)`. **Hidden tests:** for example
  `483/490`.
- **Time:** the attempt's wall time in minutes, until the agent stopped by
  itself (or hit the cap).
- **TTFS:** time to first success. It is the mean wall time of the row's
  *passing* attempts, and `n/a` when none passed.
- **Pass@ 1h / 2h / 4h:** the share of attempts that passed **and finished**
  within 1, 2 or 4 hours. It uses the **finish time**, not the snapshots. So
  a model that passed at its 1 h snapshot but kept working until 2.5 h reads
  0% / 0% / 100%, as Opus does on slide 65.
- **Snapshots:** the work is also scored at 1, 2 and 4 hours. Those scores
  are listed under the table, not counted in Pass@.
- **Input:** fresh input + cache reads + cache writes. **Output**, **Turns**
  and **Cost** come from opencode's own stream.
- **Cost:** computed from the `cost` prices in `opencode.json`. It is `n/a`
  for a model without prices. The example has prices only for Opus 5.5 and
  Sonnet 5.5. Add your corporate prices to get a Cost for the others.
- **Footer:** `one attempt per row · hidden tests v2 (490) · via LiteLLM`.
  When a row has several attempts (from `--attempts N`, or from running the
  same model and variant again), it shows the first attempt, and Pass@ and
  TTFS cover all of them. The footer then says so.

**† after a model name:** the attempt ran in the source-only sandbox (see
[Source-only sandbox](#source-only-sandbox-v110)). All attempts with
`r8-sandbox` v1.1.0 or later carry it.

**Non-standard runs.** Only attempts run by slide 65's rules (the 8-hour cap
and no Nexus mirror) are ranked. Every other scored attempt, a test run with a
short `--time-limit` or a run with `R8_CARGO_MIRROR`, is
listed below the ranked table under *Non-standard runs (time limit or mirror
differs from the slide-65 rules)*. That table has no Rank column. Instead each
row shows its **Cap (min)** and **Mirror** (`yes` / `no`), and the other
columns mean the same as above. Its rows are grouped by model, thinking level,
cap and mirror, so a test run never becomes, or changes, a ranked row.

Attempts that never really ran (LiteLLM unreachable, a wrong key, quota, a
stopped run, a scoring failure) are recorded as `infra: …` and are **not**
ranked. A model failing the task is ranked. An infrastructure problem is not.

Only corporate runs appear here. Slide 65's own run records are not shipped,
because they contain a full solution. Put the two tables side by side.

## Using the Nexus mirror (optional)

> **Do not use `R8_CARGO_MIRROR` for now.** With it set, the scorer's
> `cargo fetch` runs inside the port's own directory on a network with a
> route out, and cargo there honours a `.cargo/config.toml` the model wrote
> (for example `build.rustc` or `rustc-wrapper`), which can run the model's
> own code as root with network access. This is a known, unfixed issue.
> Leave the switch off; every crate earlier r8 ports used is baked in.

By default nothing in the sandbox can reach a package registry. Every crate
the task needs is baked into the image. To let the agent use your internal
Nexus instead, pass this to the runner:

```sh
-e R8_CARGO_MIRROR=https://nexus.corp.example/repository/crates-proxy/   # cargo sparse index
```

When it is set:

- in the sandbox, cargo is pointed at that URL instead of the offline copy,
  and its host is added to the proxy's allowlist;
- the scorer first runs `cargo fetch --locked` against the mirror, on a
  network with a route out (see the warning above), then builds and tests
  the port offline on its internal network from exactly those crates, as it
  does without a mirror. The record keeps the mirror URL, so `r8 score`
  rescores it the same way;
- the run is listed under **Non-standard runs** in `LEADERBOARD.md`, with
  `Mirror: yes`, and is never ranked.

The agent's choice of crates is then no longer limited to the baked set, so
these runs are not comparable with slide 65. Leave the switches off for
ranked results.

## Rescoring a run

`r8 score` builds and tests a run's harvested port again, with the same
scorer, and rewrites `LEADERBOARD.md`:

```sh
export R8_TESTS_KEY="$(cat /srv/r8/tests.key)"
docker run --rm -v /var/run/docker.sock:/var/run/docker.sock \
  -v /srv/r8:/srv/r8 -e R8_HOME=/srv/r8 \
  -e R8_TESTS_KEY \
  ghcr.io/abralock/r8-runner:v1.3.0 \
  score /srv/r8/runs/claude-opus-5-5/<run_id>/claude-opus-5-5.r8_shogun_rust.<run_id>.json
```

Use it when scoring was interrupted (the record says
`infra: scoring: … (r8 score rescores it)`). A rescored record then joins
the ranking. To rewrite `LEADERBOARD.md` without scoring anything, use
`… r8-runner:v1.3.0 leaderboard`.

## Stopping a run safely

```sh
docker stop -t 60 r8-opus-high
```

`docker stop` sends SIGTERM. The runner then:

- removes the sandbox and the proxy;
- deletes the per-attempt copy of your key;
- records the attempt as `infra: interrupted …`, so it is not ranked;
- rewrites `LEADERBOARD.md`;
- exits with code 130.

`-t 60` gives it a minute for this instead of Docker's default 10 seconds.
Ctrl-C on a foreground run does the same.

Do not use `docker kill` or `docker rm -f` on the runner. If the runner is
killed, the sandbox keeps going until the proxy's own cap (the time limit
plus 10 minutes) cuts it off from LiteLLM. To clean up after a kill:

```sh
docker ps -a --filter name=r8-                 # find r8-sandbox-<run_id>-<suffix> and r8-egress-<run_id>-<suffix>
docker rm -f r8-sandbox-<run_id>-<suffix> r8-egress-<run_id>-<suffix>
docker network rm r8-net-<run_id>-<suffix>
```

`<suffix>` is six random characters per attempt (the record's
`docker_suffix`). Check the run id and suffix before you remove anything:
another `R8_HOME`'s run may be using its own `r8-…` containers right now.

The next `r8 run` deletes any key file a killed run left behind.

## What is offline and what is not

**Offline (baked into the images):**

- Rust 1.100.0 and the crate registry (every crate earlier r8 ports used, plus
  common helpers)
- the shogun-core source and the reference app's source (to read; nothing
  in the image can run them)
- PostgreSQL 17
- opencode 2.2.5 and its LiteLLM provider, plus ripgrep for its search tools

There is no fetch of models.dev, npm, crates.io or updates.
The scorer builds the port on an internal Docker network with no route out
(with `R8_CARGO_MIRROR` set, a `cargo fetch` from Nexus comes first; see
[the mirror](#using-the-nexus-mirror-optional)).

**Not offline:**

- **LiteLLM.** The sandbox reaches the `baseURL` host from `opencode.json`,
  through the egress proxy, and nothing else. Before each attempt, the
  runner checks that LiteLLM answers through the proxy and that another
  host does not.
- **Nexus**, only if you set `R8_CARGO_MIRROR`: the
  sandbox through the proxy, and the scorer's `cargo fetch`.
- **Pulling the images** from `ghcr.io`, once. doctor pulls any that are
  missing. If your network mirrors ghcr.io under another name, point the
  runner at it with `-e R8_SANDBOX_IMAGE=… -e R8_EGRESS_IMAGE=…
  -e R8_RUST_IMAGE=… -e R8_TEST_IMAGE=… -e R8_PG_IMAGE=…`.

The network path to LiteLLM (DNS, firewall, TLS) is yours to provide. If
LiteLLM's certificate is signed by an internal CA that a stock Debian image
does not trust, opencode in the sandbox cannot connect. The first attempt
then ends as `infra: …`.

## The hidden tests and their key

The 490 hidden tests and their expected answers are **not** readable in this
repo or in any image. They ship as one age-encrypted file inside `r8-tests`.
The decryption key is held by the owner. It is not in the repo, any image or
GitHub Actions. You carry the key file into the network yourself, keep it at
`/srv/r8/tests.key` with `chmod 600`, and pass its contents as
`R8_TESTS_KEY`: `export R8_TESTS_KEY="$(cat /srv/r8/tests.key)"`, then
`-e R8_TESTS_KEY` (by name, never `-e R8_TESTS_KEY=…` on the command line).

The key goes only to the short-lived `r8-tests` containers. They decrypt the
tests into memory, run them against the port and exit. The sandbox, where
the model works, never receives the key or the tests. Never put the key in
`opencode.json` or in this repo.

## Troubleshooting

`doctor` (and the start of every `run`) prints one line per check, then
`doctor: ok` or `doctor: N problem(s)`. Each problem is a `FAIL` line, or a
`skip` line when a check could not run. The exact messages follow, with what
to do. `/srv/r8` stands for your `R8_HOME`, `<…>` for details that vary.

**Before any check** (printed on stderr, exit code 2):

| Message | What to do |
|---|---|
| `error: R8_HOME is not set: pass -e R8_HOME=/srv/r8 and mount that directory at the same path (-v /srv/r8:/srv/r8)` | Add `-e R8_HOME=/srv/r8 -v /srv/r8:/srv/r8`. |
| `error: R8_HOME must be an absolute path (got '<value>')` | Use a full path such as `/srv/r8`. |
| `error: R8_HOME /srv/r8 does not exist (mount it: -v /srv/r8:/srv/r8)` | Create the directory on the host, and mount it. |
| `error: --model must be litellm/<model-id> (got '<value>')` | Write the model as `litellm/<id>`, for example `litellm/claude-opus-5-5`. |
| `error: --attempts and --time-limit must be at least 1` | Fix the number. |
| `error: another r8 run holds R8_HOME/.r8.lock` | Another run is using this `R8_HOME`. Wait for it, stop it, or use another directory. A lock left by a crash does not block. |
| `error: R8_TESTS_KEY missing (pass -e R8_TESTS_KEY with the hidden-test key)` | From `r8 score`: run `export R8_TESTS_KEY="$(cat /srv/r8/tests.key)"`, then add `-e R8_TESTS_KEY`. |

**Docker socket**

| Message | What to do |
|---|---|
| `ok   Docker socket reachable: server <version>` | Fine. |
| `FAIL Docker socket reachable: cannot talk to Docker (mount -v /var/run/docker.sock:/var/run/docker.sock): <docker's error>` | Add `-v /var/run/docker.sock:/var/run/docker.sock`. If it is mounted, the socket may live elsewhere on this host (rootless Docker) or be blocked by a security policy. |
| `FAIL Docker socket reachable: cannot talk to Docker (mount -v /var/run/docker.sock:/var/run/docker.sock): docker CLI not found` | Only outside the runner image: install the docker CLI. |
| `skip images: no Docker`, `skip R8_HOME same path on the host: no Docker`, `skip R8_TESTS_KEY decrypts the hidden tests: no Docker` | These follow from the socket problem above. Fix that first. No summary line is printed in this case. |

**opencode.json** (`<path>` is the file that was read: `/srv/r8/opencode.json`,
or the baked `/opt/r8/opencode.json` when yours is missing)

| Message | What to do |
|---|---|
| `ok   opencode.json template: via <host> (<path>)` | Fine. `<host>` is the LiteLLM host the sandbox may reach. During `run`, the model reference is shown first: `litellm/<id>#<variant> via <host> (<path>)`. |
| `FAIL opencode.json template: <path>: apiKey is still sk-REPLACE_ME; baseURL is still the example host litellm.example.internal (put the LiteLLM baseURL and key in /srv/r8/opencode.json)` | You have not created `/srv/r8/opencode.json` yet, or you kept the placeholders. Do step 3. Either half of the message can appear alone. |
| `FAIL opencode.json template: <path>: not valid JSON: <error>` | Fix the JSON syntax (a trailing comma is a common cause). |
| `FAIL opencode.json template: <path>: the top level must be a JSON object` | The file must start with `{`. |
| `FAIL opencode.json template: <path>: no provider 'litellm' (expected providers.litellm)` | The provider must be named `litellm`, under `providers`. |
| `FAIL opencode.json template: <path>: providers.litellm.settings.baseURL is not set` | Add `settings.baseURL`. |
| `FAIL opencode.json template: <path>: baseURL '<url>' has no host` | Use a full URL, such as `https://litellm.corp.example/v1`. |
| `FAIL opencode.json template: {env:NAME} in <path> but NAME is not set (pass -e NAME)` | The file names an environment variable, for example `"apiKey": "{env:LITELLM_API_KEY}"`, that the runner did not get. Set it in your shell and add `-e NAME` (for example `export LITELLM_API_KEY=sk-…` and `-e LITELLM_API_KEY`). |
| `FAIL opencode.json template: model '<id>' is not in <path> (have: <ids>)` | From `run`: the `--model` id is not in the file. Add it, or fix the spelling. |
| `FAIL opencode.json template: variant '<v>' is not defined for model '<id>' (have: high, medium, low)` | From `run`: use one of the listed variants. `(have: none)` means the model has no variants, so leave out `--variant`. |
| `FAIL opencode.json template: /srv/r8/opencode.json: not found, and there is no baked template at /opt/r8/opencode.json` | Only outside the runner image. Create `/srv/r8/opencode.json`. |

**Images** (one line per image: sandbox, egress, scorer-rust, tests, postgres)

| Message | What to do |
|---|---|
| `ok   image <ref>: present` / `ok   image <ref>: pulled` | Fine. |
| `FAIL image <ref>: not present and could not be pulled: <docker's error>` | Pull it by hand (step 1), or load it from a mirror and pass the matching `R8_*_IMAGE` variable. A scanner block shows up here. |

**R8_HOME at the same path**

| Message | What to do |
|---|---|
| `ok   R8_HOME same path on the host: /srv/r8` | Fine. |
| `FAIL R8_HOME same path on the host: R8_HOME must be mounted at the same path on the host (-v /srv/r8:/srv/r8)` | The runner sees a different directory than the host. Mount it at the identical path: `-v /srv/r8:/srv/r8 -e R8_HOME=/srv/r8`. |
| `FAIL R8_HOME same path on the host: R8_HOME is not writable: <error>` | Make the directory writable (`sudo chown "$USER" /srv/r8`), and check that the mount is not read-only. |
| `skip R8_HOME same path on the host: needs ghcr.io/abralock/r8-postgres:17-alpine-v1.3.0` | The check uses that image. Fix its image line first. |

**The hidden-test key**

| Message | What to do |
|---|---|
| `ok   R8_TESTS_KEY decrypts the hidden tests: 490 scenarios` | Fine. |
| `FAIL R8_TESTS_KEY decrypts the hidden tests: R8_TESTS_KEY missing (pass -e R8_TESTS_KEY with the hidden-test key)` | Run `export R8_TESTS_KEY="$(cat /srv/r8/tests.key)"`, then add `-e R8_TESTS_KEY`. If you did, the variable is empty in this shell (a new terminal, or `sudo` dropped it). |
| `FAIL R8_TESTS_KEY decrypts the hidden tests: R8_TESTS_KEY does not decrypt the hidden tests (wrong key)` | The file holds a different key. Bring the right key file. |
| `FAIL R8_TESTS_KEY decrypts the hidden tests: R8_TESTS_KEY did not reach the r8-tests container` | Rare. Check that the value is not empty and has no stray quoting. |
| `FAIL R8_TESTS_KEY decrypts the hidden tests: r8-tests --list exited <code> and printed '<text>', expected 490` | The `r8-tests` image did not run properly. Re-pull it and read the printed text. |
| `skip R8_TESTS_KEY decrypts the hidden tests: needs ghcr.io/abralock/r8-tests:v1.3.0` | Fix the `r8-tests` image line first. |

**During a run**

- `  attempt 1/1: … infra: …`: the attempt did not really run, so it is not
  ranked. The text says why: a LiteLLM auth error (wrong `sk-…` key), a
  quota or rate limit, LiteLLM unreachable, `sandbox network check failed …`
  (the proxy could not reach LiteLLM), or `opencode made no model call`.
- `stopping: every later attempt would fail the same way: …`: with
  `--attempts N`, the run stops early on auth, quota, rate-limit or
  unreachable errors, so it does not spend time on attempts that cannot work.
- `    proxy refused: <hosts>`: the agent tried to reach hosts other than
  LiteLLM. This is normal and harmless. It is only reported.
- `interrupted (…): attempt N stopped and recorded as infra`: the run was
  stopped (see [Stopping a run safely](#stopping-a-run-safely)).
