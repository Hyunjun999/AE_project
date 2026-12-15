#!/usr/bin/env bash
# Publish the local desk through a Cloudflare quick tunnel (no account needed).
#
#   scripts/tunnel.sh          # tunnels http://localhost:8000
#   scripts/tunnel.sh 8001     # e.g. the demo desk
#
# cloudflared prints a https://<random words>.trycloudflare.com address; it changes every time the tunnel
# restarts. Set APP_PASSWORD in backend/.env before sharing it: the tunnel makes the desk public.
set -euo pipefail
PORT="${1:-8000}"
command -v cloudflared >/dev/null || { echo "cloudflared is not installed: https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/" >&2; exit 1; }
exec cloudflared tunnel --no-autoupdate --url "http://localhost:$PORT"
