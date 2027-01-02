#!/usr/bin/env bash
# Promote the exact OCI archives exercised on native runners. Move latest last.
set -euo pipefail
[[ ${GITHUB_ACTIONS:-} = true && $GITHUB_REF == refs/heads/main ]]
current() {
  test "$(gh api "repos/$GITHUB_REPOSITORY/commits/main" --jq .sha)" = "$GITHUB_SHA"
}
current
echo "$GH_TOKEN" | skopeo login --username "$GITHUB_ACTOR" --password-stdin ghcr.io
trap 'skopeo logout ghcr.io' EXIT
repo=docker://ghcr.io/tagundo/elichika
digest() { skopeo inspect --raw "$1" | sha256sum | cut -d' ' -f1; }
for phase in pinned moving; do
  for variant in server tools latest; do
    current
    src="oci:$RUNNER_TEMP/verified/$variant/layout:$variant"
    tag=$variant
    if [[ $phase == pinned ]]; then
      tag="$variant-$GITHUB_SHA"
      if [[ $variant == latest ]]; then tag="$GITHUB_SHA"; fi
    fi
    expected=$(digest "$src")
    skopeo copy --retry-times 3 --preserve-digests --all "$src" "$repo:$tag"
    test "$(digest "$repo:$tag")" = "$expected"
    echo "Verified $tag sha256:$expected"
  done
done
