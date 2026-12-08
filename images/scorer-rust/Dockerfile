# r8-scorer-rust: builds, tests and runs the ported Rust service. Rust 1.100.0,
# the offline crate registry from r8-crates, and no JVM.
# Build from the repo root:
#   docker build --platform linux/amd64 -f images/scorer-rust/Dockerfile \
#     --build-arg CRATES_IMAGE=r8-crates:local .
ARG CRATES_IMAGE=ghcr.io/abralock/r8-crates:v1.1.0
FROM ${CRATES_IMAGE} AS crates

FROM rust:1.100.0-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends pkg-config curl \
    && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/* && ! command -v java
ENV CARGO_HOME=/usr/local/cargo
COPY --from=crates /registry /opt/cargo-registry
COPY --from=crates /cargo-config.toml /usr/local/cargo/config.toml
