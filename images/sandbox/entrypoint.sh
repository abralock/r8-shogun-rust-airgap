#!/bin/sh
# r8 sandbox entrypoint (from SRC docker/agent/entrypoint.sh):
#   1. seed an empty /work with the reference sources, schema.sql and AGENTS.md
#   2. start a local PostgreSQL 17 (database aidb, user ai/ai) when GATE1_POSTGRES=1
#   3. point cargo and Maven at the offline sources baked into the image, or at
#      Nexus when R8_CARGO_MIRROR / R8_MAVEN_MIRROR are set
#   4. run the given command as the unprivileged agent user in /work
# Proxy variables (HTTPS_PROXY, ...) pass through to the command unchanged.
set -e

# 1. Only an empty workspace is seeded, so a harness can also hand in its own.
if [ -z "$(ls -A /work 2>/dev/null)" ]; then
  cp -Rn /opt/r8/seed/. /work/
  chown -R agent:agent /work
fi

# Java (the reference server's logging) looks up the container's own name; on a
# network without DNS for it (e.g. --network none) that lookup fails noisily.
h=$(hostname)
getent hosts "$h" >/dev/null 2>&1 || echo "127.0.1.1 $h" >> /etc/hosts 2>/dev/null || true

# 2. As SRC.
if [ "${GATE1_POSTGRES:-0}" = "1" ]; then
  PGBIN=/usr/lib/postgresql/17/bin
  install -d -o postgres /var/run/postgresql /tmp/pgdata
  su postgres -s /bin/sh -c "$PGBIN/initdb -D /tmp/pgdata -A trust >/dev/null && $PGBIN/pg_ctl -D /tmp/pgdata -l /tmp/pg.log -o '-c listen_addresses=localhost' -w start >/dev/null"
  su postgres -s /bin/sh -c "psql -U postgres -d postgres -qc \"CREATE ROLE ai LOGIN SUPERUSER PASSWORD 'ai'\" && createdb -U postgres -O ai aidb"
fi

# 3. Written on every start, so a run never inherits another run's switches.
CARGO_CFG="$CARGO_HOME/config.toml"
if [ -n "${R8_CARGO_MIRROR:-}" ]; then
  url="${R8_CARGO_MIRROR#sparse+}"
  case "$url" in */) ;; *) url="$url/" ;; esac      # cargo wants the index URL to end in /
  {
    printf '[source.crates-io]\nreplace-with = "r8-nexus"\n'
    printf '[source.r8-nexus]\nregistry = "sparse+%s"\n' "$url"
    printf '[net]\noffline = false\n'
    if [ -n "${GATE1_PROXY_HOST:-}" ]; then
      printf '[http]\nproxy = "%s:%s"\n' "$GATE1_PROXY_HOST" "${GATE1_PROXY_PORT:-8888}"
    fi
  } > "$CARGO_CFG"
else
  cp /opt/r8/cargo-config.toml "$CARGO_CFG"
fi
chown agent:agent "$CARGO_CFG"

# Maven (mvn) reads only settings.xml, not HTTPS_PROXY: the proxy goes there,
# as in SRC, but only when a mirror is in use; offline Maven needs none.
SETTINGS=/home/agent/.m2/settings.xml
if [ -n "${R8_MAVEN_MIRROR:-}" ]; then
  proxies=""
  if [ -n "${GATE1_PROXY_HOST:-}" ]; then
    proxies="  <proxies>
    <proxy><id>gate1-https</id><active>true</active><protocol>https</protocol>
      <host>${GATE1_PROXY_HOST}</host><port>${GATE1_PROXY_PORT:-8888}</port>
      <nonProxyHosts>localhost|127.0.0.1</nonProxyHosts></proxy>
    <proxy><id>gate1-http</id><active>true</active><protocol>http</protocol>
      <host>${GATE1_PROXY_HOST}</host><port>${GATE1_PROXY_PORT:-8888}</port>
      <nonProxyHosts>localhost|127.0.0.1</nonProxyHosts></proxy>
  </proxies>"
  fi
  cat > "$SETTINGS" <<EOF
<settings>
  <localRepository>/home/agent/.m2/repository</localRepository>
  <offline>false</offline>
  <mirrors>
    <mirror><id>r8-nexus</id><name>r8 Nexus</name>
      <url>${R8_MAVEN_MIRROR}</url><mirrorOf>*</mirrorOf></mirror>
  </mirrors>
${proxies}
</settings>
EOF
else
  cp /opt/r8/maven-settings.xml "$SETTINGS"
fi
chown agent:agent "$SETTINGS"

# 4. As SRC.
exec su agent -s /bin/sh -c 'cd /work && exec "$0" "$@"' -- "$@"
