#!/usr/bin/env bash
# Arka plan servislerini kalıcı yapar: systemd kullanıcı birimleri (sudo gerekmez, linger ile açılışta kalkar).
#   scripts/install-services.sh            # kur ve başlat (tmux oturumları varsa kapatılır)
#   scripts/install-services.sh status     # durum
#   scripts/install-services.sh remove     # kaldır (tmux düzenine dönmek için scripts/after-reboot.sh)
#
# Birimler:
#   agentnetops-lab.service       (oneshot) izleme yığını + test ağı temiz kurulum; açılışta bir kez
#   agentnetops-exporter.service  Prometheus exporter + state/topology.json        (127.0.0.1:9342)
#   agentnetops-listen.service    Alertmanager webhook → olay kuyruğu
#   agentnetops-viewer.service    operasyon konsolu                                 (127.0.0.1:9343)
#   agentnetops-graph.service     containerlab graph                                (127.0.0.1:50080)
# Hepsi Restart=always; çökünce 5 sn sonra kalkar. Loglar: journalctl --user -u agentnetops-<ad> -f
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STATE="${AGENTNETOPS_STATE:-/home/tasarimproje/state}"
UNIT_DIR="$HOME/.config/systemd/user"
SERVICES=(exporter listen viewer graph)

status() {
  systemctl --user --no-pager list-units 'agentnetops-*' --all
  loginctl show-user "$USER" -p Linger
}

remove() {
  for s in "${SERVICES[@]}" lab; do
    systemctl --user disable --now "agentnetops-$s.service" 2>/dev/null || true
    rm -f "$UNIT_DIR/agentnetops-$s.service"
  done
  systemctl --user daemon-reload
  echo "kaldırıldı"
}

unit() {  # ad, açıklama, komut
  cat > "$UNIT_DIR/agentnetops-$1.service" <<EOF
[Unit]
Description=AgentNetOps $2
# Yalnız sıralama (Wants değil): servis yeniden başlarken test ağı sıfırlanmasın
After=agentnetops-lab.service

[Service]
Type=simple
WorkingDirectory=$ROOT
Environment=AGENTNETOPS_STATE=$STATE
Environment=PYTHONUNBUFFERED=1
ExecStart=$3
Restart=always
RestartSec=5

[Install]
WantedBy=default.target
EOF
}

install() {
  loginctl show-user "$USER" -p Linger | grep -q yes || loginctl enable-linger "$USER"
  mkdir -p "$UNIT_DIR"
  cat > "$UNIT_DIR/agentnetops-lab.service" <<EOF
[Unit]
Description=AgentNetOps izleme yığını + test ağı (açılışta bir kez)

[Service]
Type=oneshot
RemainAfterExit=yes
WorkingDirectory=$ROOT
Environment=AGENTNETOPS_STATE=$STATE
# Docker sistem servisi kullanıcı biriminden önce hazır olmayabilir
ExecStartPre=/bin/sh -c 'for i in \$(seq 60); do docker info >/dev/null 2>&1 && exit 0; sleep 2; done; exit 1'
ExecStart=/usr/bin/docker compose -f monitoring/compose.yaml up -d
ExecStart=$ROOT/scripts/lab.sh reset
TimeoutStartSec=900

[Install]
WantedBy=default.target
EOF
  unit exporter "exporter" "$ROOT/.venv/bin/agentnetops-exporter"
  unit listen "Alertmanager webhook" "$ROOT/.venv/bin/agentnetops listen"
  unit viewer "operasyon konsolu" "$ROOT/.venv/bin/agentnetops-viewer"
  unit graph "containerlab graph" "/usr/bin/containerlab graph -t lab/banka/topology.clab.yml --srv 127.0.0.1:50080"
  systemctl --user daemon-reload

  # tmux düzeninden geçiş: aynı portları tutan oturumları kapat
  for s in ano-exporter ano-listen ano-view ano-graph; do
    tmux kill-session -t "$s" 2>/dev/null && echo "   tmux $s kapatıldı" || true
  done
  # Test ağı zaten ayaktaysa şimdi sıfırlama yapma (deney sürüyor olabilir); yalnız açılışta çalışsın
  systemctl --user enable agentnetops-lab.service
  if docker ps --format '{{.Names}}' | grep -q '^clab-agentnetops-r1$'; then
    echo "   test ağı ayakta: agentnetops-lab bu sefer atlandı (açılışta çalışacak)"
  else
    systemctl --user start agentnetops-lab.service
  fi
  for s in "${SERVICES[@]}"; do
    systemctl --user enable --now "agentnetops-$s.service"
  done
  sleep 8
  status
  curl -s 127.0.0.1:9342/metrics | grep -c '^frr_' | xargs echo "exporter metrik sayısı:"
  curl -s -o /dev/null -w "konsol HTTP %{http_code}\n" 127.0.0.1:9343/
}

case "${1:-install}" in
  install) install ;;
  status) status ;;
  remove) remove ;;
  *) echo "kullanım: $0 [install|status|remove]"; exit 2 ;;
esac
