# r8-sandbox: where the agent (opencode) ports shogun-core to Rust, with no
# internet: everything it needs is in the image.
#   Rust 1.100.0          + the offline crate registry from r8-crates
#   Java 8 (/opt/java8)   the reference server only; no java on PATH, no other JDK
#   Maven 3.8.8           offline, with the reference app's local repository (m2-v1)
#   PostgreSQL 17         started by the entrypoint when GATE1_POSTGRES=1
#   opencode 2.2.5        its OpenAI-compatible provider (LiteLLM) is built in;
#                         ripgrep 15.1.0 on PATH for its grep/glob/list tools
# /opt/r8/seed is copied into an empty /work by the entrypoint.
# Build from the repo root (linux/amd64):
#   docker build --platform linux/amd64 -f images/sandbox/Dockerfile \
#     --build-arg CRATES_IMAGE=r8-crates:local -t r8-sandbox:local --load .
ARG CRATES_IMAGE=ghcr.io/abralock/r8-crates:v1.0.0
FROM ${CRATES_IMAGE} AS crates
FROM eclipse-temurin:8-jdk AS java8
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
# No Java from apt: Debian's maven package pulls in Java 17.
RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates curl git gnupg less procps python3 unzip xz-utils zstd \
        gcc libc6-dev pkg-config \
    && install -d /usr/share/postgresql-common/pgdg \
    && curl -fsSL https://www.postgresql.org/media/keys/ACCC4CF8.asc -o /usr/share/postgresql-common/pgdg/apt.postgresql.org.asc \
    && echo "deb [signed-by=/usr/share/postgresql-common/pgdg/apt.postgresql.org.asc] https://apt.postgresql.org/pub/repos/apt bookworm-pgdg main" > /etc/apt/sources.list.d/pgdg.list \
    && apt-get update && apt-get install -y --no-install-recommends postgresql-17 \
    && rm -rf /var/lib/apt/lists/*

# Java 8 and Maven 3.8.8 (Apache archive tarball, sha512 pinned).
COPY --from=java8 /opt/java/openjdk /opt/java8
ARG MAVEN_VERSION=3.8.8
ARG MAVEN_SHA512=332088670d14fa9ff346e6858ca0acca304666596fec86eea89253bd496d3c90deae2be5091be199f48e09d46cec817c6419d5161fb4ee37871503f472765d00
RUN curl -fsSL -o /tmp/maven.tar.gz \
        "https://archive.apache.org/dist/maven/maven-3/${MAVEN_VERSION}/binaries/apache-maven-${MAVEN_VERSION}-bin.tar.gz" \
    && echo "${MAVEN_SHA512}  /tmp/maven.tar.gz" | sha512sum -c - \
    && install -d /opt/maven && tar xzf /tmp/maven.tar.gz -C /opt/maven --strip-components=1 \
    && rm /tmp/maven.tar.gz && ln -s /opt/maven/bin/mvn /usr/local/bin/mvn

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

RUN useradd -m -s /bin/bash agent && install -d -o agent -g agent /work /home/agent/.cargo /home/agent/.m2

# The reference app's Maven repository (GitHub release m2-v1). Its
# _remote.repositories files tie each artifact to the repository id it came
# from (central, nexus.terrestris.de...); without them every artifact counts as
# locally installed, so it stays usable when R8_MAVEN_MIRROR mirrors * to Nexus.
ARG M2_URL=https://github.com/abralock/r8-shogun-rust-airgap/releases/download/m2-v1/r8-m2-v1.tar.zst
ARG M2_SHA256=8e5ad5d9e4f3517b7a6455e617ab831d8ba9303d24e9ac080844096606f57916
RUN curl -fsSL -o /tmp/m2.tar.zst "$M2_URL" \
    && echo "${M2_SHA256}  /tmp/m2.tar.zst" | sha256sum -c - \
    && zstd -dc /tmp/m2.tar.zst | tar -xf - -C /home/agent/.m2 --no-same-owner \
    && mv /home/agent/.m2/m2 /home/agent/.m2/repository && rm /tmp/m2.tar.zst \
    && find /home/agent/.m2/repository -name _remote.repositories -delete \
    && chown -R agent:agent /home/agent/.m2

COPY images/sandbox/maven-settings.xml /opt/r8/maven-settings.xml
COPY --from=shogun /shogun-core /opt/r8/seed/reference/shogun-core
COPY cases/r8_shogun_rust/reference-app /opt/r8/seed/reference/reference-app
COPY cases/r8_shogun_rust/schema.sql images/sandbox/AGENTS.md /opt/r8/seed/
COPY images/sandbox/entrypoint.sh /usr/local/bin/r8-sandbox-entrypoint
RUN chmod 755 /usr/local/bin/r8-sandbox-entrypoint \
    && cp /opt/r8/cargo-config.toml /home/agent/.cargo/config.toml \
    && cp /opt/r8/maven-settings.xml /home/agent/.m2/settings.xml \
    && chown agent:agent /home/agent/.cargo/config.toml /home/agent/.m2/settings.xml

# JAVA_HOME is for mvn; java itself stays off PATH. The OPENCODE_* defaults keep
# opencode from fetching the models.dev catalog or updates (the harness sets them too).
ENV JAVA_HOME=/opt/java8 \
    RUSTUP_HOME=/usr/local/rustup CARGO_HOME=/home/agent/.cargo \
    PATH=/usr/local/cargo/bin:$PATH \
    PGHOST=localhost PGPORT=5432 PGUSER=ai PGPASSWORD=ai PGDATABASE=aidb \
    OPENCODE_DISABLE_MODELS_FETCH=1 OPENCODE_DISABLE_AUTOUPDATE=1

# Fail the build if anything put a JDK on PATH or the toolchains are wrong.
RUN ! command -v java && ! command -v javac && test ! -e /usr/lib/jvm \
    && /opt/java8/bin/java -version 2>&1 | grep -q 'version "1\.8\.' \
    && mvn -v | grep -q '^Apache Maven 3\.8\.8' \
    && rustc --version | grep -q '^rustc 1\.100\.0' && cargo --version \
    && test -f /opt/r8/seed/reference/shogun-core/shogun-core-main/pom.xml

LABEL r8.opencode.version=$OPENCODE_VERSION r8.rust.version=1.100.0
WORKDIR /work
ENTRYPOINT ["/usr/local/bin/r8-sandbox-entrypoint"]
