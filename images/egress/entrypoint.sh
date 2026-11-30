#!/bin/sh
# Build /etc/tinyproxy/allowlist.txt from R8_ALLOW_HOSTS (comma-separated hosts,
# optional scheme / :port / path, whitespace ignored), then run tinyproxy.
set -eu
OUT=/etc/tinyproxy/allowlist.txt
: > "$OUT"
n=0
IFS=','
for h in ${R8_ALLOW_HOSTS:-}; do
  h=$(printf '%s' "$h" | tr -d ' \t\r\n' | tr 'A-Z' 'a-z')
  h=${h#*://}; h=${h%%/*}
  case "$h" in \[*) ;; *) h=${h%%:*} ;; esac
  [ -n "$h" ] || continue
  printf '^%s$\n' "$(printf '%s' "$h" | sed 's/[][\.^$*+?(){}|]/\\&/g')" >> "$OUT"
  n=$((n+1))
done
unset IFS
if [ "$n" -eq 0 ]; then
  echo "R8_ALLOW_HOSTS is empty" >&2
  exit 64
fi
exec tinyproxy -d -c /etc/tinyproxy/tinyproxy.conf
