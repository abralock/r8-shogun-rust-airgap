# r8-postgres: the scorer's PostgreSQL 17, from the official postgres:17-alpine
# with two hardening steps so it passes the vulnerability gate (tests/image/vuln_scan.sh):
#   * `apk upgrade` takes Alpine's security fixes released since the base image;
#   * upstream's `gosu` is built with an old Go (scanners flag its standard
#     library), so it is replaced by Alpine's `su-exec`, which takes the same
#     arguments the entrypoint uses (`gosu postgres <cmd> ...`).
# Build: docker build --platform linux/amd64 -t r8-postgres:local images/postgres
FROM postgres:17-alpine
# Two steps on purpose: the first layer deletes the old binary (a whiteout that
# scanners honour), the second adds the link. Overwriting it in one step leaves
# scanners still reporting the old binary from the base layer.
RUN apk upgrade --no-cache \
    && apk add --no-cache su-exec \
    && rm /usr/local/bin/gosu
RUN ln -s "$(command -v su-exec)" /usr/local/bin/gosu \
    && gosu nobody true
