#!/bin/sh
# Only the combined image uses this switch. Keep the server PID and old CLI arguments.
set -eu
case "${ELICHIKA_TOOLS_ENABLED:-false}" in
    false)
        exec /root/elichika/elichika rebuild_assets keep_alive "$@"
        ;;
    true)
        # With cap_drop ALL a root process may not even traverse /data.
        # Refuse root independently of the mount owner before entering it.
        if [ "$(id -u)" = 0 ]; then
            echo 'The NAS tools require an unprivileged UID' >&2
            exit 64
        fi
        cd /data
        exec /usr/local/bin/python -I -B -u /opt/elichika/docker/tools/runtime.py "$@"
        ;;
    *)
        echo 'ELICHIKA_TOOLS_ENABLED must be true or false' >&2
        exit 64
        ;;
esac
