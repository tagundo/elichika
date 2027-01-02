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
cleanup() {
  if [[ $? != 0 ]]; then "${compose[@]}" logs --tail 50 || true; fi
  "${compose[@]}" down --timeout 65
}
trap cleanup EXIT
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
