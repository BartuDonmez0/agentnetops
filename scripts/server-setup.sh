#!/usr/bin/env bash
# AgentNetOps sunucu kurulumu — Ubuntu Server 24.04 LTS, root olarak bir kez çalıştırılır.
# Tekrar çalıştırılabilir (idempotent): kurulu olanı atlar.
#
# Kullanım:
#   sudo TEAM_USERS="bartu tunahan" ./scripts/server-setup.sh
#   sudo TEAM_USERS="bartu tunahan" HARDEN_SSH=1 ENABLE_UFW=1 ./scripts/server-setup.sh
#
# HARDEN_SSH=1  parola ile SSH girişini kapatır. YALNIZ her kullanıcının
#               ~/.ssh/authorized_keys dosyası doluysa uygulanır (kilitlenmeyi önler).
# ENABLE_UFW=1  dışarıdan gelen her şeyi kapatır, yalnız tailscale0 ve yerel ağdan SSH açık kalır.
#               Docker'ın yayınladığı portlar UFW'yi atlar; bu yüzden compose servisleri
#               zaten 127.0.0.1'e bağlanır (monitoring/compose.yaml).
set -euo pipefail

TEAM_USERS="${TEAM_USERS:-}"
HARDEN_SSH="${HARDEN_SSH:-0}"
ENABLE_UFW="${ENABLE_UFW:-0}"
TS_HOSTNAME="${TS_HOSTNAME:-agentnetops}"
STATE_DIR=/home/tasarimproje/state          # ortak durum: lab kilidi, yedekler, denetim kaydı, olaylar
TEAM_GROUP=agentnetops

log() { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }
warn() { printf '\033[1;33m[uyarı] %s\033[0m\n' "$*"; }

[[ $EUID -eq 0 ]] || { echo "root olarak çalıştır: sudo $0"; exit 1; }
. /etc/os-release
[[ "${ID}" == "ubuntu" && "${VERSION_ID}" == "24.04" ]] || warn "Ubuntu 24.04 bekleniyordu, bulunan: ${PRETTY_NAME}"
[[ -n "$TEAM_USERS" ]] || { echo "TEAM_USERS boş. Örnek: TEAM_USERS=\"bartu tunahan\""; exit 1; }

log "Temel paketler"
export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -y -q ca-certificates curl gnupg git make jq tmux htop iproute2 \
  python3 python3-venv python3-pip ufw openssh-server "linux-modules-extra-$(uname -r)" || \
apt-get install -y -q ca-certificates curl gnupg git make jq tmux htop iproute2 \
  python3 python3-venv python3-pip ufw openssh-server   # extra modül paketi olmayan çekirdekler için

log "Docker (resmi depo)"
if ! command -v docker >/dev/null; then
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
  chmod a+r /etc/apt/keyrings/docker.asc
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu ${VERSION_CODENAME} stable" \
    > /etc/apt/sources.list.d/docker.list
  apt-get update -q
  apt-get install -y -q docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
fi
systemctl enable --now docker

log "Containerlab"
if ! command -v containerlab >/dev/null; then
  bash -c "$(curl -sL https://get.containerlab.dev)"
fi
containerlab version | head -n 3

log "uv (Python ortam yöneticisi)"
if ! command -v uv >/dev/null; then
  curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR=/usr/local/bin sh
fi

log "Çekirdek modülleri: sch_netem (paket kaybı senaryosu)"
modprobe sch_netem || warn "sch_netem yüklenemedi: 'Yüksek paket kaybı' senaryosu çalışmaz"
echo sch_netem > /etc/modules-load.d/agentnetops.conf

log "Kullanıcılar ve gruplar"
getent group "$TEAM_GROUP" >/dev/null || groupadd "$TEAM_GROUP"
getent group clab_admins >/dev/null || groupadd clab_admins   # containerlab'ı sudo'suz çalıştırmak için
for u in $TEAM_USERS; do
  id "$u" >/dev/null 2>&1 || adduser --disabled-password --gecos "" "$u"
  usermod -aG docker,clab_admins,"$TEAM_GROUP" "$u"
  install -d -m 700 -o "$u" -g "$u" "/home/$u/.ssh"
  touch "/home/$u/.ssh/authorized_keys"; chown "$u:$u" "/home/$u/.ssh/authorized_keys"; chmod 600 "/home/$u/.ssh/authorized_keys"
done

log "Ortak durum dizini: $STATE_DIR"
for d in "" backups audit incidents runs; do
  install -d -m 2775 -o root -g "$TEAM_GROUP" "$STATE_DIR/$d"
done
# API anahtarı: yalnız takım grubu okur, depoya girmez
if [[ ! -f "$STATE_DIR/.env" ]]; then
  printf 'DEEPSEEK_API_KEY=\nLLM_BASE_URL=https://api.deepseek.com\nLLM_MODEL=\n' > "$STATE_DIR/.env"
fi
chown root:"$TEAM_GROUP" "$STATE_DIR/.env"; chmod 640 "$STATE_DIR/.env"

log "Uyku modunu kapat"
systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target >/dev/null
mkdir -p /etc/systemd/logind.conf.d
printf '[Login]\nHandleLidSwitch=ignore\nHandleLidSwitchExternalPower=ignore\nIdleAction=ignore\n' \
  > /etc/systemd/logind.conf.d/agentnetops.conf

log "Tailscale"
if ! command -v tailscale >/dev/null; then
  curl -fsSL https://tailscale.com/install.sh | sh
fi
systemctl enable --now tailscaled
if ! tailscale status >/dev/null 2>&1; then
  echo "Tarayıcıda açılacak bağlantıyla sunucuyu tailnet'e ekle:"
  tailscale up --ssh --hostname "$TS_HOSTNAME"
else
  tailscale set --ssh --hostname "$TS_HOSTNAME"
fi
tailscale ip -4 || true

if [[ "$HARDEN_SSH" == "1" ]]; then
  log "SSH sertleştirme"
  missing=0
  for u in $TEAM_USERS; do
    [[ -s "/home/$u/.ssh/authorized_keys" ]] || { warn "$u için authorized_keys boş"; missing=1; }
  done
  if [[ $missing -eq 0 ]]; then
    printf 'PasswordAuthentication no\nKbdInteractiveAuthentication no\nPermitRootLogin no\n' \
      > /etc/ssh/sshd_config.d/10-agentnetops.conf
    sshd -t && systemctl reload ssh
  else
    warn "Anahtarı olmayan kullanıcı var; parola girişi açık bırakıldı (Tailscale SSH yine çalışır)"
  fi
fi

if [[ "$ENABLE_UFW" == "1" ]]; then
  log "UFW"
  ufw default deny incoming
  ufw default allow outgoing
  ufw allow in on tailscale0
  ufw allow from 192.168.0.0/16 to any port 22 proto tcp comment 'yerel ağdan SSH (yedek yol)'
  ufw --force enable
fi

log "Bitti. Elle yapılacaklar:"
cat <<EOF
  1. BIOS: "Restore on AC Power Loss" = Power On.
  2. Tailscale yönetim panelinde bu makinede "Disable key expiry".
  3. Her kullanıcı yeniden giriş yapsın (docker / clab_admins grupları için).
  4. $STATE_DIR/.env içine DEEPSEEK_API_KEY ve LLM_MODEL yaz (model adını DeepSeek fiyat sayfasından doğrula).
  5. Her geliştirici kendi kopyasını alsın:  git clone <repo> ~/agentnetops
  6. Grafana'yı tailnet'e aç:  sudo tailscale serve --bg --https=443 http://127.0.0.1:3000
EOF
