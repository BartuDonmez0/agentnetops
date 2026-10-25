#!/usr/bin/env bash
# Sunucu yeniden başladıktan sonra her şeyi geri getirir.
#   scripts/after-reboot.sh
# Neden gerekli: Docker container'ları kendiliğinden kalkar ama containerlab'ın kurduğu veth linkleri ve
# açılış komutları (exec) geri gelmez; tmux oturumları (exporter, webhook, topoloji) de silinir.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STATE="${AGENTNETOPS_STATE:-/home/tasarimproje/state}"
cd "$ROOT"

# systemd birimleri kuruluysa (scripts/install-services.sh) her şey onlarla kalkar; tmux düzeni yedek yoldur
if [ -f "$HOME/.config/systemd/user/agentnetops-lab.service" ]; then
  echo "==> systemd birimleri (test ağı sıfırlanır)"
  systemctl --user restart agentnetops-lab.service
  systemctl --user restart agentnetops-exporter agentnetops-listen agentnetops-viewer agentnetops-graph
  sleep 15
  .venv/bin/agentnetops check | tail -3
  exec scripts/install-services.sh status
fi

echo "==> İzleme yığını"
docker compose -f monitoring/compose.yaml up -d

echo "==> Test ağı (temiz kurulum, tüm sağlık testleri geçene kadar bekler)"
scripts/lab.sh reset

echo "==> Arka plan servisleri (tmux)"
start() {  # ad, komut
  tmux has-session -t "$1" 2>/dev/null && { echo "   $1 zaten çalışıyor"; return; }
  tmux new -d -s "$1" "cd $ROOT && $2 2>&1 | tee -a $STATE/$1.log"
  echo "   $1 başlatıldı"
}
start ano-exporter "make exporter"
start ano-listen "make listen"
start ano-graph "containerlab graph -t lab/topology.clab.yml --srv 127.0.0.1:50080"
start ano-view "make viewer"

sleep 15
echo "==> Kontrol"
.venv/bin/agentnetops check | tail -3
curl -s 127.0.0.1:9342/metrics | grep -c '^frr_' | xargs echo "   exporter metrik sayısı:"
tmux ls
