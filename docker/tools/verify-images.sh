#!/usr/bin/env bash
set -euo pipefail
[[ ${GITHUB_ACTIONS:-} = true && "$(go env GOARCH)" = "$ARCH" ]]
mkdir -p "$RUNNER_TEMP/images"
for variant in latest server tools; do
  out="$RUNNER_TEMP/images/$variant"
  mkdir -p "$out"
  docker buildx build --platform "linux/$ARCH" -f docker/Dockerfile.tools --target "$variant" \
    --provenance=false --sbom=false --progress=plain \
    --label org.opencontainers.image.source=https://github.com/tagundo/elichika \
    --label org.opencontainers.image.revision="$GITHUB_SHA" --label io.elichika.variant="$variant" \
    --output "type=oci,dest=$out/$ARCH.tar" .
  skopeo copy "oci-archive:$out/$ARCH.tar" "docker-daemon:elichika-$variant:local"
  docker image inspect "elichika-$variant:local" --format '{{.Architecture}} {{.Id}} {{.Config.User}}'
  test "$(docker image inspect "elichika-$variant:local" --format '{{.Architecture}}')" = "$ARCH"
  (cd "$out" && sha256sum "$ARCH.tar" > "$ARCH.sha256" && cat "$ARCH.sha256")
done
bash docker/tools/check-mode.sh
bash docker/tools/check-upgrade.sh
bash docker/tools/check-image.sh
