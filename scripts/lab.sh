#!/usr/bin/env bash
# Asıl test ağını yönetir. Sunucuda iki kişi çalıştığı için her işlem ortak kilitle sıralanır.
#   scripts/lab.sh up | down | status | reset | shell <node>
# Kişisel deneme ağı için ayrı isimli bir topoloji kullan (örn. lab/sandbox-<ad>.clab.yml);
# asıl ağ ile isim ve mgmt alt ağı çakışmamalı.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
LAB_DIR="${AGENTNETOPS_LAB_DIR:-$ROOT/lab/banka}"
TOPO="$LAB_DIR/topology.clab.yml"
LAB="${AGENTNETOPS_LAB:-banka}"
LOCK="${AGENTNETOPS_STATE:-/home/tasarimproje/state}/lab.lock"
# Systemd süresi Docker, kurulum/anahtar üretimi ve kilit beklemesini de kapsar.
# Sağlık kontrolünü sınırla; bu sınır tüm servisin süresinde biteceğini garanti etmez.
STARTUP_TIMEOUT="${AGENTNETOPS_STARTUP_TIMEOUT:-300}"
if [[ ! "$STARTUP_TIMEOUT" =~ ^[0-9]+$ ]] || (( 10#$STARTUP_TIMEOUT < 1 || 10#$STARTUP_TIMEOUT > 600 )); then
  echo "AGENTNETOPS_STARTUP_TIMEOUT 1 ile 600 arasında tam sayı olmalı" >&2; exit 2
fi
STARTUP_TIMEOUT=$((10#$STARTUP_TIMEOUT))

with_lock() {
  mkdir -p "$(dirname "$LOCK")"
  exec 9>"$LOCK"
  if ! flock -w 600 9; then
    echo "Lab kilidi 10 dk içinde alınamadı (başka biri deney çalıştırıyor olabilir)"; exit 1
  fi
  echo "$(date -Is) $USER $*" >&9
  "$@"
}

# Cihazların startup-config'i depodaki configs/'ın çalışma kopyasıdır (runtime/, git dışı):
# write memory kalıcı olur; reset bu kopyaları depodaki temiz hâle döndürür (fabrika ayarı).
fresh_runtime() {
  rm -rf "$LAB_DIR/runtime/configs" "$LAB_DIR/runtime/secrets"; mkdir -p "$LAB_DIR/runtime"
  cp -a "$LAB_DIR/configs" "$LAB_DIR/runtime/configs"
  "$ROOT/.venv/bin/python" "$LAB_DIR/tools/gen_ipsec.py" "$LAB_DIR" --secrets   # IPsec PSK: rastgele, git dışı
  "$ROOT/.venv/bin/python" "$LAB_DIR/tools/gen_pki.py" "$LAB_DIR"                # iç CA + sunucu sertifikaları
  "$ROOT/.venv/bin/python" "$LAB_DIR/tools/gen_aaa.py" "$LAB_DIR"                # RADIUS anahtarı, parolalar
}
ensure_runtime() {
  [ -d "$LAB_DIR/runtime/configs" ] && [ -f "$LAB_DIR/runtime/secrets/radius.secret" ] && [ -d "$LAB_DIR/runtime/pki" ] || fresh_runtime
}

# Operatör MPLS omurgası mpls_router/mpls_iptunnel ve vrf modüllerini ister. Modüller ayrıcalıklı bir container'dan
# çekirdeğin kendi otomatik yükleme yoluyla yüklenir (FRR zebra açılışta MPLS desteğine bakar); host'ta sysctl yok.
kernel_modules() {
  docker run --rm --privileged --network none agentnetops/frr-sec:10.2.1 sh -c \
    "ip route add 10.255.255.255/32 encap mpls 100 dev lo; ip link add m type vrf table 1" >/dev/null 2>&1 || true
}

wait_converged() {
  # Tüm sağlık testleri (OSPF, BGP, varsayılan rota, erişim, yol, firewall akışı) geçene kadar bekle
  "$ROOT/.venv/bin/agentnetops" check --wait "$STARTUP_TIMEOUT" && { echo "Ağ yakınsadı, tüm testler geçti"; return 0; }
  echo "Uyarı: ${STARTUP_TIMEOUT} sn içinde yakınsamadı"; return 1
}

start_lab() {
  ensure_runtime
  kernel_modules
  containerlab deploy -t "$TOPO" --reconfigure
  wait_converged
}
reset_lab() {
  kernel_modules
  containerlab destroy -t "$TOPO" --cleanup
  fresh_runtime
  containerlab deploy -t "$TOPO"
  wait_converged
}

case "${1:-}" in
  up)     with_lock start_lab ;;
  down)   with_lock containerlab destroy -t "$TOPO" --cleanup ;;
  reset)  with_lock reset_lab ;;
  status) containerlab inspect -t "$TOPO" ;;
  shell)  docker exec -it "clab-$LAB-${2:?node adı}" vtysh ;;
  *) echo "kullanım: $0 up|down|reset|status|shell <node>"; exit 2 ;;
esac
