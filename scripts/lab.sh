#!/usr/bin/env bash
# Asıl test ağını yönetir. Sunucuda iki kişi çalıştığı için her işlem ortak kilitle sıralanır.
#   scripts/lab.sh up | down | status | reset | shell <node>
# Kişisel deneme ağı için ayrı isimli bir topoloji kullan (örn. lab/sandbox-<ad>.clab.yml);
# asıl ağ ile isim ve mgmt alt ağı çakışmamalı.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TOPO="$ROOT/lab/topology.clab.yml"
LAB=agentnetops
LOCK="${AGENTNETOPS_STATE:-/home/tasarimproje/state}/lab.lock"

with_lock() {
  mkdir -p "$(dirname "$LOCK")"
  exec 9>"$LOCK"
  if ! flock -w 600 9; then
    echo "Lab kilidi 10 dk içinde alınamadı (başka biri deney çalıştırıyor olabilir)"; exit 1
  fi
  echo "$(date -Is) $USER $*" >&9
  "$@"
}

wait_converged() {
  # BGP iki eBGP oturumu ve OSPF tam komşulukları kurulana kadar bekle (en fazla 90 sn)
  for _ in $(seq 1 45); do
    up=0
    for r in r1 r2; do
      docker exec "clab-$LAB-$r" vtysh -c "show bgp summary json" 2>/dev/null \
        | jq -e '.ipv4Unicast.peers | to_entries | all(.value.state == "Established")' >/dev/null && up=$((up+1))
    done
    if [[ $up -eq 2 ]]; then
      # BGP kuruldu; OSPF, erişim ve yol testleri de geçene kadar bekle
      "$ROOT/.venv/bin/agentnetops" check --wait 90 && { echo "Ağ yakınsadı, tüm testler geçti"; return 0; }
      return 1
    fi
    sleep 2
  done
  echo "Uyarı: 90 sn içinde yakınsamadı"; return 1
}

case "${1:-}" in
  up)     with_lock containerlab deploy -t "$TOPO" --reconfigure && wait_converged ;;
  down)   with_lock containerlab destroy -t "$TOPO" --cleanup ;;
  reset)  with_lock bash -c "containerlab destroy -t '$TOPO' --cleanup; containerlab deploy -t '$TOPO'" && wait_converged ;;
  status) containerlab inspect -t "$TOPO" ;;
  shell)  docker exec -it "clab-$LAB-${2:?node adı}" vtysh ;;
  *) echo "kullanım: $0 up|down|reset|status|shell <node>"; exit 2 ;;
esac
