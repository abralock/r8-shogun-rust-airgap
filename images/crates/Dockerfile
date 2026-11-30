# r8-crates: offline cargo registry (cargo-local-registry tree) + cargo config.
# Build from the repo root:  docker build --platform linux/amd64 -f images/crates/Dockerfile .
FROM rust:1.100.0-slim-bookworm AS build
RUN apt-get update && apt-get install -y --no-install-recommends \
        pkg-config libssl-dev ca-certificates \
    && rm -rf /var/lib/apt/lists/*
RUN cargo install cargo-local-registry --locked
COPY fixtures/cargo-locks/*.lock fixtures/cargo-locks/*.toml /fixtures/
COPY crates/helpers /helpers
COPY images/crates/sync.sh /sync.sh
# --no-delete (inside sync.sh) keeps crates from earlier syncs; each lock adds to /registry.
RUN sh /sync.sh
COPY images/crates/cargo-config.toml /cargo-config.toml

FROM scratch
COPY --from=build /registry /registry
COPY --from=build /cargo-config.toml /cargo-config.toml
