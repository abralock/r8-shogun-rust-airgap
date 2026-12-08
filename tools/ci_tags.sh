#!/usr/bin/env bash
# CI only: which image tags this workflow run publishes, written to $GITHUB_ENV.
#   git tag vX.Y.Z pushed  -> images: vX.Y.Z + sha-<7>;  r8-postgres: 17-alpine-vX.Y.Z + sha-<7>
#                             (up to v1.1.0 r8-postgres was published as plain 17-alpine)
#   push to main (or a dispatch on a branch) -> images: sha-<7> (+ main);
#                             r8-postgres: sha-<7> (+ main). Release tags never move.
# Also: SHORT; RUN_TAG / PG_TAG (the tag this run published, for its own tests
# and the anonymous pull); TESTS_TAG (the r8-tests tag to test against: this
# release on a tag run, else TESTS_RELEASE (default RELEASE): a published
# r8-tests tag, since r8-tests is published by its own workflow and RELEASE's
# own r8-tests exists only once its git tag is pushed).
set -euo pipefail
short=${GITHUB_SHA::7}
release=${RELEASE:?RELEASE must be set (the current release tag, e.g. v1.3.0)}
tests_release=${TESTS_RELEASE:-$release}
if [ "${GITHUB_REF_TYPE:-}" = tag ]; then
  tag=$GITHUB_REF_NAME
  case "$tag" in v[0-9]*) ;; *) echo "not a release tag: $tag" >&2; exit 1 ;; esac
  tags="$tag sha-$short";      pg_tags="17-alpine-$tag sha-$short"
  run_tag=$tag;                pg_tag=17-alpine-$tag;  tests_tag=$tag
else
  tags="sha-$short";           pg_tags="sha-$short"
  if [ "${GITHUB_REF_NAME:-}" = main ]; then tags="$tags main"; pg_tags="$pg_tags main"; fi
  run_tag="sha-$short";        pg_tag="sha-$short"; tests_tag=$tests_release
fi
{
  echo "SHORT=$short"
  echo "TAGS=$tags"
  echo "PG_TAGS=$pg_tags"
  echo "RUN_TAG=$run_tag"
  echo "PG_TAG=$pg_tag"
  echo "TESTS_TAG=$tests_tag"
} | tee -a "${GITHUB_ENV:-/dev/stdout}"
