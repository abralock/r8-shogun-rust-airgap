#!/usr/bin/env bash
# vuln_scan.sh IMAGE NAME [OUTDIR] -- the vulnerability gate every image passes before it is pushed.
#
# Fails (exit 1) when IMAGE has a HIGH or CRITICAL vulnerability that already has
# a fixed version (OS packages and language libraries alike). Findings with no fix
# released yet are reported but do not fail: nothing can be upgraded to remove them.
# This mirrors what the corporate scanner blocks (see docs/vulnerability-policy.md).
#
# Writes to OUTDIR (default: scan-reports/):
#   NAME.trivy.json   every finding, all severities (for the security team)
#   NAME.summary.txt  counts by severity, split into fixable / no fix yet
#   NAME.cdx.json     CycloneDX SBOM: every package in the image
# Accepted exceptions go in .trivyignore at the repo root (every image) or in
# .trivyignore.NAME (that image only), one CVE id per line, each with a comment
# saying why, who accepted it and until when.
set -euo pipefail
IMAGE="${1:?usage: vuln_scan.sh IMAGE NAME [OUTDIR]}"
NAME="${2:?usage: vuln_scan.sh IMAGE NAME [OUTDIR]}"
OUT="$(mkdir -p "${3:-scan-reports}" && cd "${3:-scan-reports}" && pwd)"
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
# Trivy 0.77.0, pinned by digest (not a moving tag, not a third-party action).
TRIVY_IMG="${TRIVY_IMG:-aquasec/trivy@sha256:6c905f47039ccead7e05e9c452b9a880e02d5a410d7eb6b70fa71fd9f7f54a36}"
CACHE_VOL="${TRIVY_CACHE_VOL:-r8-trivy-cache}"

[ -f "$ROOT/.trivyignore" ] || { echo "missing $ROOT/.trivyignore" >&2; exit 2; }
IGNORE="$(mktemp)"; trap 'rm -f "$IGNORE"' EXIT
cat "$ROOT/.trivyignore" > "$IGNORE"
if [ -f "$ROOT/.trivyignore.$NAME" ]; then
  echo "== exceptions for $NAME: $(grep -c '^CVE-' "$ROOT/.trivyignore.$NAME") CVE(s) from .trivyignore.$NAME"
  cat "$ROOT/.trivyignore.$NAME" >> "$IGNORE"
fi
chmod 644 "$IGNORE"
trivy() {
  docker run --rm -v /var/run/docker.sock:/var/run/docker.sock -v "$CACHE_VOL":/root/.cache \
    -v "$OUT":/out -v "$IGNORE":/ignore:ro "$TRIVY_IMG" "$@"
}

echo "== vulnerability scan: $NAME ($IMAGE)"
trivy image -q --scanners vuln --ignorefile /ignore --format json -o "/out/$NAME.trivy.json" "$IMAGE"
trivy image -q --format cyclonedx -o "/out/$NAME.cdx.json" "$IMAGE"

python3 -I - "$OUT/$NAME.trivy.json" "$NAME" <<'EOF' | tee "$OUT/$NAME.summary.txt"
import collections, json, sys
data, name = json.load(open(sys.argv[1])), sys.argv[2]
fix, nofix, blocking = collections.Counter(), collections.Counter(), []
for r in data.get("Results") or []:
    for v in r.get("Vulnerabilities") or []:
        sev = v.get("Severity", "UNKNOWN")
        if v.get("FixedVersion"):
            fix[sev] += 1
            if sev in ("HIGH", "CRITICAL"):
                blocking.append(f'  {sev:8} {v["VulnerabilityID"]:18} {v["PkgName"]} '
                                f'{v.get("InstalledVersion", "")} -> {v["FixedVersion"]}  [{r.get("Type", "")}]')
        else:
            nofix[sev] += 1
order = ["CRITICAL", "HIGH", "MEDIUM", "LOW", "UNKNOWN"]
print(f"{name}: " + ", ".join(f"{s} {fix[s]} fixable / {nofix[s]} no fix yet" for s in order))
if blocking:
    print(f"{name}: BLOCKED, {len(blocking)} HIGH/CRITICAL finding(s) with a fix available:")
    print("\n".join(sorted(set(blocking))))
else:
    print(f"{name}: PASS, no HIGH/CRITICAL finding with a fix available")
EOF
! grep -q ': BLOCKED' "$OUT/$NAME.summary.txt"
