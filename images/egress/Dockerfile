# r8-egress: the sandbox's only way out. An allowlist forward proxy; the allowed
# hosts come from R8_ALLOW_HOSTS at start (LiteLLM host, plus Nexus hosts).
FROM alpine:3.24
RUN apk upgrade --no-cache && apk add --no-cache tinyproxy \
    && adduser -S -D -H tinyproxy 2>/dev/null; \
    mkdir -p /etc/tinyproxy && chown tinyproxy /etc/tinyproxy
COPY tinyproxy.conf /etc/tinyproxy/tinyproxy.conf
COPY entrypoint.sh /usr/local/bin/entrypoint.sh
RUN chmod 755 /usr/local/bin/entrypoint.sh
EXPOSE 8888
USER tinyproxy
ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
