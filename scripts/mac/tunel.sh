#!/usr/bin/env bash
# Mac'ten dose-server'a SSH tüneli: konsol, Grafana, Prometheus, Alertmanager, topoloji, exporter.
# Kullanım: scripts/mac/tunel.sh ac | kapat | durum | sekmeler
set -euo pipefail

HOST="${ANO_HOST:-100.107.179.18}"
USER_="${ANO_USER:-bartu}"
KEY="${ANO_KEY:-$HOME/.ssh/id_ed25519}"
SOCK="$HOME/.ssh/agentnetops-tunel.sock"
PORTS=(9343 3000 9090 9093 50080 9342)
URLS=(
  "http://127.0.0.1:50080"
  "http://127.0.0.1:9343"
  "http://127.0.0.1:3000/dashboards?query=AgentNetOps"
  "http://127.0.0.1:9090/alerts"
  "http://127.0.0.1:9093"
  "http://127.0.0.1:9342/metrics"
)

tailscale_bin() {
  command -v tailscale 2>/dev/null || echo /Applications/Tailscale.app/Contents/MacOS/Tailscale
}

acik_mi() { ssh -F /dev/null -S "$SOCK" -O check x 2>/dev/null; }

ac() {
  if acik_mi; then echo "Tünel zaten açık."; return; fi
  local ts; ts="$(tailscale_bin)"
  if [ -x "$ts" ] && "$ts" status 2>/dev/null | grep -q "$HOST.*offline"; then
    echo "dose-server Tailscale'de offline: sunucu kapalı ya da ağsız." >&2; exit 1
  fi
  local fwd=()
  for p in "${PORTS[@]}"; do fwd+=(-L "$p:127.0.0.1:$p"); done
  ssh -F /dev/null -i "$KEY" -f -N -M -S "$SOCK" \
    -o ExitOnForwardFailure=yes -o ServerAliveInterval=20 -o ServerAliveCountMax=30 \
    -o ConnectTimeout=10 "${fwd[@]}" "$USER_@$HOST"
  echo "Tünel açıldı: ${PORTS[*]}"
}

kapat() {
  if acik_mi; then ssh -F /dev/null -S "$SOCK" -O exit x 2>/dev/null; echo "Tünel kapatıldı."
  else echo "Açık tünel yok."; fi
}

durum() {
  if acik_mi; then echo "Tünel: açık"; else echo "Tünel: kapalı"; fi
  for p in "${PORTS[@]}"; do
    if curl -s -o /dev/null -m 3 "http://127.0.0.1:$p/"; then echo "  $p ✓"; else echo "  $p ✗"; fi
  done
}

sekmeler() { for u in "${URLS[@]}"; do open "$u"; done; }

case "${1:-durum}" in
  ac) ac ;;
  kapat) kapat ;;
  durum) durum ;;
  sekmeler) sekmeler ;;
  *) echo "Kullanım: $0 ac | kapat | durum | sekmeler" >&2; exit 2 ;;
esac
