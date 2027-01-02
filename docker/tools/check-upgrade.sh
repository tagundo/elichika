#!/usr/bin/env bash
# Never bind any repository path or existing installation as server data.
set -euo pipefail
[[ ${GITHUB_ACTIONS:-} = true && -n ${RUNNER_TEMP:-} ]]
old=ghcr.io/tagundo/elichika@sha256:f44bcf929d8ccff74f7463c23baefa5b84be39ba9196ece20513e82da027801e
dir=$(mktemp -d "$RUNNER_TEMP/legacy.XXXXXXXX")
cid=
cleanup() {
  if [[ -n "$cid" ]]; then
    docker rm -f "$cid" >/dev/null
  fi
}
trap cleanup EXIT
start() {
  local image=$1 code
  shift
  echo "Checking $image"
  cid=$(docker run -d --mount "type=bind,src=$dir,dst=/data" -p 127.0.0.1:8080:8080 "$@" "$image")
  for i in $(seq 1 300); do
    code=$(curl -sL --max-redirs 3 --max-time 4 --noproxy '*' -o "$RUNNER_TEMP/admin-response" -w '%{http_code}' http://127.0.0.1:8080/webui/admin/ || true)
    if [[ "$code" == 200 ]] && test -s "$RUNNER_TEMP/admin-response"; then
      # Check every interface in the network namespace, including unpublished ports.
      docker exec "$cid" sh -exc 'test -s /data/config.json && test -s /data/userdata.db && test -s /data/serverdata.db
        test -x /root/elichika/elichika
        test ! -e /data/.nas-owner && test ! -e /data/assets
        ! grep -Ei ":(2244|2242) .* 0A " /proc/net/tcp /proc/net/tcp6'
      return
    fi
    if [[ "$code" != 000 && "$code" != 503 ]]; then break; fi
    [[ $(docker inspect -f '{{.State.Running}}' "$cid") == true ]] || break
    sleep 2
  done
  echo "Admin WebUI readiness failed (HTTP $code)" >&2
  docker inspect -f '{{.State.Status}} {{.State.ExitCode}}' "$cid" >&2
  docker logs "$cid" 2>&1 | grep -Ei 'panic:|permission denied|no such file|fatal:|^goroutine |^[[:space:]]+.*[.]go:[0-9]+' | tail -20 >&2 || true
  return 1
}
stop() {
  docker stop --timeout 90 "$cid" >/dev/null
  docker rm "$cid" >/dev/null
  cid=
}
check_data() {
  # Use a disposable schema marker in each DB, not a checksum of a live SQLite file.
  sudo python3 - "$dir" "$1" <<'PY'
import json, pathlib, secrets, sqlite3, sys
root = pathlib.Path(sys.argv[1])
seed = sys.argv[2] == "seed"
p = root / "config.json"
cfg = json.loads(p.read_bytes())
marker = root / "test-marker"
if seed:
    token = secrets.token_hex(24)
    marker.write_text(token)
    cfg.update(admin_password=token, webui_language="ko", cdn_cache_dir="/data/packs")
    p.write_text(json.dumps(cfg))
    (root / "packs").mkdir(exist_ok=True)
    (root / "packs" / "marker").write_text(token)
token = marker.read_text()
assert cfg["admin_password"] == token and cfg["webui_language"] == "ko" and cfg["cdn_cache_dir"] == "/data/packs"
assert (root / "packs" / "marker").read_text() == token
for name in ["userdata.db", "serverdata.db"]:
    db = sqlite3.connect((root / name).as_uri() + "?mode=rw", uri=True)
    if seed:
        db.execute("create table upgrade_check (marker text)")
        db.execute("insert into upgrade_check values (?)", (name + token,))
        db.commit()
    assert db.execute("select marker from upgrade_check").fetchall() == [(name + token,)]
    assert db.execute("pragma integrity_check").fetchall() == [("ok",)]
    db.close()
print("Persistent DBs, administrator settings and cache passed", sys.argv[2])
PY
}
start "$old"
stop
check_data seed
start elichika-latest:local
stop
check_data latest
start elichika-server:local
docker exec "$cid" sh -c '! command -v python3 && test ! -e /usr/local/bin/tools-gateway'
stop
check_data server
start elichika-latest:local -e ELICHIKA_TOOLS_ENABLED=false -e ELICHIKA_TOOLS_IP=192.0.2.1
stop
check_data rollback
dir=$(mktemp -d "$RUNNER_TEMP/fresh.XXXXXXXX")
start elichika-latest:local
stop
echo 'Legacy upgrade, slim switch, return and fresh startup passed'
