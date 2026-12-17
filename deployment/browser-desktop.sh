#!/usr/bin/env bash
set -euo pipefail
umask 077
export DISPLAY=:99
Xvfb "$DISPLAY" -screen 0 1440x900x24 -nolisten tcp &
display_pid=$!
worker_pid=
cleanup() {
  if [ -n "$worker_pid" ]; then
    kill -TERM "$worker_pid" 2>/dev/null || true
    wait "$worker_pid" || true
  fi
  kill "$display_pid" 2>/dev/null || true
}
trap cleanup EXIT
trap 'exit 0' TERM INT
for attempt in {1..30}; do
  if xdpyinfo >/dev/null 2>&1; then break; fi
  sleep 0.25
done
xdpyinfo >/dev/null
openbox >/tmp/openbox.log 2>&1 &
if [ -n "${VNC_PASSWORD:-}" ]; then
  printf '%s\n' "$VNC_PASSWORD" > /tmp/sentinel-vnc-password
  listen_args=()
  if [ -n "${VNC_LISTEN_ADDRESS:-}" ]; then
    listen_args=(-listen "$VNC_LISTEN_ADDRESS")
  fi
  x11vnc -display "$DISPLAY" -rfbport 5900 -passwdfile /tmp/sentinel-vnc-password "${listen_args[@]}" \
    -forever -shared -noxdamage > /tmp/vnc.log 2>&1 &
fi
python -m app.worker "$@" &
worker_pid=$!
wait "$worker_pid"
