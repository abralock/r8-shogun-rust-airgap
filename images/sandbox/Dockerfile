# r8-sandbox: where the agent (opencode) ports shogun-core to Rust, with no
# internet: everything it needs is in the image.
#   Rust 1.100.0          + the offline crate registry from r8-crates
#   shogun-core source    the original Java code and the reference app, to read
#   PostgreSQL 17         started by the entrypoint when GATE1_POSTGRES=1
#   opencode 2.2.5        its OpenAI-compatible provider (LiteLLM) is built in;
#                         ripgrep 15.1.0 on PATH for its grep/glob/list tools
# /opt/r8/seed is copied into an empty /work by the entrypoint.
#
# Source-only (v1.1.0+): no JVM, no Maven, no jar anywhere. v1.0.x also carried
# Java 8, Maven 3.8 and the reference app's 567-jar Maven repository so the
# agent could run the original; those 2017-era jars (log4j 1.2, jackson-databind
# 2.9, commons-collections 3.2.1, h2 1.4...) make corporate image scanners
# reject the image. The label r8.java.reference=none tells the harness, which
# then drops the "run the original" instructions from the prompt.
# Build from the repo root (linux/amd64):
#   docker build --platform linux/amd64 -f images/sandbox/Dockerfile \
#     --build-arg CRATES_IMAGE=r8-crates:local -t r8-sandbox:local --load .
ARG CRATES_IMAGE=ghcr.io/abralock/r8-crates:v1.2.0
FROM ${CRATES_IMAGE} AS crates
FROM rust:1.100.0-slim-bookworm AS rust

# The original library at the pinned commit, without its git history. The Maven
# project is the repo's src/ (parent pom, shogun-core-main, the archetype); it
# becomes reference/shogun-core/, with the licence, as in SRC's r7/r8 workspace.
FROM debian:bookworm-slim AS shogun
ARG SHOGUN_REPO=https://github.com/terrestris/shogun-core
ARG SHOGUN_COMMIT=d1881aa2f2c41d00d308ff7f794c34c76dd5a925
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates git \
    && rm -rf /var/lib/apt/lists/*
RUN git clone -q "$SHOGUN_REPO" /repo && cd /repo \
    && git -c advice.detachedHead=false checkout -q "$SHOGUN_COMMIT" \
    && test "$(git rev-parse HEAD)" = "$SHOGUN_COMMIT" \
    && rm -rf .git \
    && mkdir /shogun-core && cp -a src/. LICENSE.md /shogun-core/ \
    && test -f /shogun-core/shogun-core-main/pom.xml

FROM debian:bookworm-slim
ENV DEBIAN_FRONTEND=noninteractive LANG=C.UTF-8
# `apt-get upgrade` takes Debian's security fixes released since the base image
# (scanners flag the fixable ones first).
RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates curl git gnupg less procps python3 unzip xz-utils zstd \
        gcc libc6-dev pkg-config \
    && install -d /usr/share/postgresql-common/pgdg \
    && curl -fsSL https://www.postgresql.org/media/keys/ACCC4CF8.asc -o /usr/share/postgresql-common/pgdg/apt.postgresql.org.asc \
    && echo "deb [signed-by=/usr/share/postgresql-common/pgdg/apt.postgresql.org.asc] https://apt.postgresql.org/pub/repos/apt bookworm-pgdg main" > /etc/apt/sources.list.d/pgdg.list \
    && apt-get update && apt-get install -y --no-install-recommends postgresql-17 \
    && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/*

# opencode as in SRC (pinned GitHub release binary, checked against the
# release's SHA256SUMS), linux-x64 only. 2.2.5 maps "@ai-sdk/openai-compatible"
# to a provider inside its own binary, so nothing is fetched from npm at run time.
ARG OPENCODE_VERSION=2.2.5
RUN mkdir /tmp/oc-dl && cd /tmp/oc-dl \
    && base="https://github.com/anomalyco/opencode/releases/download/v${OPENCODE_VERSION}" \
    && curl -fsSLO "$base/opencode-linux-x64.tar.gz" && curl -fsSLO "$base/SHA256SUMS" \
    && grep " opencode-linux-x64.tar.gz\$" SHA256SUMS | sha256sum -c - \
    && tar xzf opencode-linux-x64.tar.gz && install -m 755 opencode /usr/local/bin/opencode \
    && cd / && rm -rf /tmp/oc-dl \
    && test "$(opencode --version)" = "opencode v${OPENCODE_VERSION}" \
    && rm -rf /tmp/opencode /root/.local/share/opencode /root/.cache/opencode \
              /root/.config/opencode /root/.local/state/opencode

# ripgrep: opencode's grep/glob/list tools run rg; without one on PATH, 2.2.5
# downloads this exact release from GitHub at run time (impossible offline).
ARG RIPGREP_VERSION=15.1.0
ARG RIPGREP_SHA256=1c9297be4a084eea7ecaedf93eb03d058d6faae29bbc57ecdaf5063921491599
RUN f="ripgrep-${RIPGREP_VERSION}-x86_64-unknown-linux-musl" \
    && curl -fsSL -o /tmp/rg.tar.gz "https://github.com/BurntSushi/ripgrep/releases/download/${RIPGREP_VERSION}/$f.tar.gz" \
    && echo "${RIPGREP_SHA256}  /tmp/rg.tar.gz" | sha256sum -c - \
    && tar xzf /tmp/rg.tar.gz -C /tmp && install -m 755 "/tmp/$f/rg" /usr/local/bin/rg \
    && rm -rf /tmp/rg.tar.gz "/tmp/$f" && rg --version | grep -q "^ripgrep ${RIPGREP_VERSION}"

# Rust: the toolchain is read-only; the agent's cargo home holds the registry config.
COPY --from=rust /usr/local/rustup /usr/local/rustup
COPY --from=rust /usr/local/cargo /usr/local/cargo
COPY --from=crates /registry /opt/cargo-registry
COPY --from=crates /cargo-config.toml /opt/r8/cargo-config.toml

RUN useradd -m -s /bin/bash agent && install -d -o agent -g agent /work /home/agent/.cargo

COPY --from=shogun /shogun-core /opt/r8/seed/reference/shogun-core
COPY cases/r8_shogun_rust/reference-app /opt/r8/seed/reference/reference-app
COPY cases/r8_shogun_rust/schema.sql images/sandbox/AGENTS.md /opt/r8/seed/
COPY images/sandbox/entrypoint.sh /usr/local/bin/r8-sandbox-entrypoint
RUN chmod 755 /usr/local/bin/r8-sandbox-entrypoint \
    && cp /opt/r8/cargo-config.toml /home/agent/.cargo/config.toml \
    && chown agent:agent /home/agent/.cargo/config.toml

# The OPENCODE_* defaults keep opencode from fetching the models.dev catalog or
# updates (the harness sets them too).
ENV RUSTUP_HOME=/usr/local/rustup CARGO_HOME=/home/agent/.cargo \
    PATH=/usr/local/cargo/bin:$PATH \
    PGHOST=localhost PGPORT=5432 PGUSER=ai PGPASSWORD=ai PGDATABASE=aidb \
    OPENCODE_DISABLE_MODELS_FETCH=1 OPENCODE_DISABLE_AUTOUPDATE=1

# Fail the build if anything brought in a JVM, Maven or a Java archive (what
# the scanners flag), or the toolchain is wrong.
RUN ! command -v java && ! command -v javac && ! command -v mvn && test ! -e /usr/lib/jvm \
    && test -z "$(find / -xdev \( -path /proc -o -path /sys \) -prune -o -type f \
         \( -name '*.jar' -o -name '*.war' -o -name '*.ear' -o -name '*.class' \) -print -quit)" \
    && rustc --version | grep -q '^rustc 1\.100\.0' && cargo --version \
    && test -f /opt/r8/seed/reference/shogun-core/shogun-core-main/pom.xml

LABEL r8.opencode.version=$OPENCODE_VERSION r8.rust.version=1.100.0 r8.java.reference=none
WORKDIR /work
ENTRYPOINT ["/usr/local/bin/r8-sandbox-entrypoint"]
