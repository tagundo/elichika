#!/usr/bin/env bash
# CI only. Keep every write inside a fresh, disposable runner checkout.
set -euo pipefail
[[ ${GITHUB_ACTIONS:-} = true ]]
test "$(id -u)" != 0
export TOOLS_UID=$(id -u) TOOLS_GID=$(id -g)
export ELICHIKA_TOOLS_IP=127.0.0.2 ELICHIKA_GAME_IP=127.0.0.1
compose=(docker compose -p nas-verify -f docker/docker-compose.tools.yml)
for path in data library tools-secrets; do
  test ! -e "docker/$path"
  mkdir -m 700 "docker/$path"
done
umask 077
secrets=docker/tools-secrets
openssl rand -hex 32 > "$secrets/password"
echo "::add-mask::$(cat "$secrets/password")"
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=127.0.0.2 \
  -addext subjectAltName=IP:127.0.0.2 -keyout "$secrets/key.pem" -out "$secrets/cert.pem" 2>/dev/null
docker run --rm --read-only --cap-drop ALL --security-opt no-new-privileges \
  --tmpfs /tmp:rw,nosuid,nodev,noexec,mode=1777 -e PYTHONPATH=/opt/elichika:/opt/elichika/modtools \
  -v "$PWD/docker/tools/test_runtime.py:/checks.py:ro" -w /opt/elichika \
  --entrypoint python elichika-tools:local -B /checks.py
# Exercise the packaged editor and SIFAC checks on each native architecture.
# Only inject the companion tests. All production modules come from the image.
docker run --rm --network none --read-only --cap-drop ALL --security-opt no-new-privileges \
  --tmpfs /tmp:rw,nosuid,nodev,noexec,mode=1777,size=1g -w /opt/elichika \
  -e PYTHONPATH=/opt/elichika:/opt/elichika/modtools:/opt/elichika/modtools/tests:/opt/elichika/tests \
  -v "$PWD/tests:/opt/elichika/tests:ro" --entrypoint python elichika-tools:local \
  -B -m unittest -v test_timeline_zip_kind test_graft_head_fit test_graft_head_material \
  test_graft_bindpose_drift test_graft_uv_islands test_reuse_empty_uv_options \
  test_sifac_update_compatibility.UpdateCompatibility.test_supported_versions_keep_their_game_and_format_guards \
  test_sifac_update_compatibility.UpdateCompatibility.test_offer_status_does_not_start_an_incompatible_download \
  test_sifac_update_compatibility.UpdateCompatibility.test_bad_envelope_is_not_persisted_as_an_offer \
  test_sifac_update_compatibility.UpdateCompatibility.test_automatic_recheck_waits_24_hours \
  test_sifac_ios_check.GateTests
cleanup() {
  if [[ $? != 0 ]]; then "${compose[@]}" logs --tail 50 || true; fi
  "${compose[@]}" down --timeout 65
}
trap cleanup EXIT
exercise() {
export ELICHIKA_TOOLS_IMAGE=$1
echo "Testing $1 on persistent NAS data"
"${compose[@]}" up --no-build --pull never -d
cid=$("${compose[@]}" ps -q elichika)
docker inspect "$cid" | jq -e '.[0] | .HostConfig.ReadonlyRootfs and
  (.Config.User | startswith("0:") | not) and (.HostConfig.CapDrop | index("ALL") != null) and
  ([.Mounts[] | select(.Destination=="/run/tools-secrets" and .RW==false)] | length == 1)'
python3 -u docker/tools/smoke.py --disposable --host "$ELICHIKA_TOOLS_IP" --ca "$secrets/cert.pem" --password "$secrets/password"
curl --noproxy '*' --fail --silent --show-error -o /dev/null http://127.0.0.1:8080/webui/admin/
docker exec "$cid" python -IB -c 'import os,stat
assert os.geteuid() > 0 and not os.access("/opt/elichika",os.W_OK)
assert not os.access("/run/tools-secrets",os.W_OK)
assert os.access("/library",os.W_OK) and os.access("/data",os.W_OK)
assert os.stat("/data").st_ino != os.stat("/library").st_ino'

"${compose[@]}" down --timeout 65
}

# Upgrade a real tools installation with the same directories, UID, login and TLS.
previous=ghcr.io/tagundo/elichika@sha256:22ac5040b21ef19fa923695010d616999dd7cb4a7527caad984c33b1a9d73f16
docker pull "$previous"
exercise "$previous"
test -s docker/data/userdata.db
echo preserved >docker/library/keep.txt
exercise elichika-tools:local
exercise elichika-latest:local
test "$(cat docker/library/keep.txt)" = preserved
