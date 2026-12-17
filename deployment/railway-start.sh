#!/usr/bin/env bash
set -euo pipefail
umask 077

# Railway mounts the profile volume at startup. Set ownership before dropping privileges.
if [ "${RAILWAY_VOLUME_MOUNT_PATH:-}" != "/state" ]; then
  printf '%s\n' "Attach a Railway volume at /state before starting TPO Sentinel." >&2
  exit 1
fi
chown pwuser:pwuser /state
chmod 700 /state
: "${DATABASE_URL:?Set the private Railway PostgreSQL DATABASE_URL reference}"
: "${DASHBOARD_PASSWORD_HASH:?Set the Argon2 dashboard password hash}"
: "${CONFIG_ENCRYPTION_KEY:?Set the configuration encryption key}"
: "${VNC_PASSWORD:?Set the remote desktop password}"
export DASHBOARD_ORIGIN="${DASHBOARD_ORIGIN:-https://${RAILWAY_PUBLIC_DOMAIN:?Generate a Railway public HTTPS domain}}"

run_as_worker=(setpriv --reuid=pwuser --regid=pwuser --init-groups --no-new-privs env HOME=/home/pwuser)
"${run_as_worker[@]}" alembic upgrade head
"${run_as_worker[@]}" /usr/local/bin/browser-desktop &
browser_pid=$!
"${run_as_worker[@]}" uvicorn app.api:app --host 0.0.0.0 --port "${PORT:-8080}" --no-access-log &
api_pid=$!

shutdown() {
  trap - EXIT TERM INT
  kill -TERM "$browser_pid" "$api_pid" 2>/dev/null || true
  wait "$browser_pid" "$api_pid" 2>/dev/null || true
}
trap shutdown EXIT
trap 'exit 0' TERM INT

# A stopped child restarts with the deployment's restart policy.
wait -n "$browser_pid" "$api_pid"
exit 1
