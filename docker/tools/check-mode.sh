#!/usr/bin/env bash
set -euo pipefail
[[ ${GITHUB_ACTIONS:-} = true && -n ${RUNNER_TEMP:-} ]]
test "$(id -u)" != 0
sandbox=$(mktemp -d "$RUNNER_TEMP/mode.XXXXXXXX")
mkdir -m 700 "$sandbox"/{data,library,keys}
deny() {
  local why=$1 code=0
  shift
  timeout 45 docker run --rm --network none --read-only --cap-drop ALL --security-opt no-new-privileges \
    -v "$sandbox/data:/data" -v "$sandbox/library:/library" -v "$sandbox/keys:/run/tools-secrets:ro" \
    "$@" elichika-latest:local >"$sandbox/denied" 2>&1 || code=$?
  if [[ "$code" != 1 && "$code" != 64 ]] || ! grep -Fq -- "$why" "$sandbox/denied"; then
    echo "Expected refusal for $why, got exit status $code" >&2
    tail -n 12 "$sandbox/denied" >&2
    exit 1
  fi
  test -z "$(find "$sandbox/data" "$sandbox/library" -mindepth 1 -print -quit)"
  echo "Refused unsafe tools setup before changing the volume ($why)"
}
enabled=(-e ELICHIKA_TOOLS_ENABLED=true)
user=(--user "$(id -u):$(id -g)")
deny 'must be true or false' -e ELICHIKA_TOOLS_ENABLED=yes
deny 'unprivileged UID' "${enabled[@]}"
deny 'password' "${enabled[@]}" "${user[@]}"
echo invalid >"$sandbox/keys/password"
deny 'generate the password' "${enabled[@]}" "${user[@]}"
openssl rand -hex 32 >"$sandbox/keys/password"
echo "::add-mask::$(cat "$sandbox/keys/password")"
deny 'specific NAS IPv4' "${enabled[@]}" "${user[@]}" -e ELICHIKA_TOOLS_IP=0.0.0.0
deny 'cert.pem' "${enabled[@]}" "${user[@]}" -e ELICHIKA_TOOLS_IP=192.0.2.1
