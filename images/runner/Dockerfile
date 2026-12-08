# r8-runner: the `r8` command (harness, scorer, leaderboard) and the docker CLI.
# It drives the host's Docker through the mounted socket, so R8_HOME must be
# mounted at the same path on the host (the paths it passes to `docker run -v`
# are host paths):
#   docker run --rm -v /var/run/docker.sock:/var/run/docker.sock \
#     -v /srv/r8:/srv/r8 -e R8_HOME=/srv/r8 -e R8_TESTS_KEY \
#     ghcr.io/abralock/r8-runner:v1.3.0 doctor
# /opt/r8 is laid out like the repo (harness/, scorers/, cases/r8_shogun_rust/,
# config/), because the harness finds the case and the example template next to
# its own package. The example template is also /opt/r8/opencode.json, used when
# R8_HOME has no opencode.json.
# Build from the repo root:
#   docker build --platform linux/amd64 -f images/runner/Dockerfile -t r8-runner:local .

# The docker CLI only: Docker's static release, pinned and checked. 29.x is
# built with a current Go (28.5.2's Go 1.25 standard library had fixable
# HIGH/CRITICAL CVEs); it needs Docker Engine 25 or newer on the host. Docker
# publishes no checksum file for these, so the sha256 is the one recorded when
# the version was pinned.
FROM debian:bookworm-slim AS dockercli
ARG DOCKER_VERSION=29.10.1
ARG DOCKER_SHA256=061642059fa7f2ed9b2f04a327a951cff4249585cf04b2661c2a6539197c9962
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl \
    && rm -rf /var/lib/apt/lists/*
RUN curl -fsSL -o /tmp/docker.tgz \
        "https://download.docker.com/linux/static/stable/x86_64/docker-${DOCKER_VERSION}.tgz" \
    && echo "${DOCKER_SHA256}  /tmp/docker.tgz" | sha256sum -c - \
    && tar xzf /tmp/docker.tgz -C /tmp docker/docker \
    && install -m 755 /tmp/docker/docker /usr/local/bin/docker \
    && rm -rf /tmp/docker.tgz /tmp/docker \
    && docker --version | grep -q "^Docker version ${DOCKER_VERSION},"

FROM python:3.12-slim
ARG DOCKER_VERSION=29.10.1
# Debian's security fixes released since the base image (the vulnerability gate
# fails on any HIGH/CRITICAL finding that has a fix).
RUN apt-get update && apt-get upgrade -y --no-install-recommends && rm -rf /var/lib/apt/lists/*
COPY --from=dockercli /usr/local/bin/docker /usr/local/bin/docker
COPY harness /opt/r8/harness
COPY scorers /opt/r8/scorers
COPY cases/r8_shogun_rust /opt/r8/cases/r8_shogun_rust
COPY config/opencode.json /opt/r8/config/opencode.json
COPY config/opencode.json /opt/r8/opencode.json
COPY pyproject.toml /opt/r8/pyproject.toml
COPY images/runner/r8 /usr/local/bin/r8
ENV PYTHONPATH=/opt/r8 PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
# The harness is stdlib only. Fail the build if a path it resolves is missing.
RUN chmod 755 /usr/local/bin/r8 \
    && find /opt/r8 -name __pycache__ -prune -exec rm -rf {} + \
    && r8 --help >/dev/null \
    && docker --version | grep -q "^Docker version ${DOCKER_VERSION}," \
    && python - <<'PY'
from pathlib import Path
from harness import agentic, config
from scorers import r8_scorer
assert agentic.CASE_DIR == Path("/opt/r8/cases/r8_shogun_rust"), agentic.CASE_DIR
assert (agentic.CASE_DIR / "prompt.md").is_file()
assert r8_scorer.SCHEMA.is_file(), r8_scorer.SCHEMA
assert config.REPO_TEMPLATE == Path("/opt/r8/config/opencode.json") and config.REPO_TEMPLATE.is_file()
assert config.BAKED_TEMPLATE.is_file()
assert "# The task" in agentic.system_text() and len(agentic.task_prompt()) > 500
PY
WORKDIR /opt/r8
# `docker stop` sends SIGTERM: the harness then removes the sandbox and the
# proxy, deletes the key file and records the attempt as infra. Give it time:
# `docker stop -t 60 <runner>`.
STOPSIGNAL SIGTERM
ENTRYPOINT ["r8"]
CMD ["--help"]
