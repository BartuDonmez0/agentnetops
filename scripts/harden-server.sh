#!/usr/bin/env bash
# dose-server güvenlik sertleştirmesi. İlke: sunucuya YALNIZ Tailscale üzerinden erişilir; internet ve ev ağı
# kapalıdır (tek istisna: Tailscale bozulursa diye ev ağından yalnız anahtarla SSH).
#
#   sudo DRY_RUN=1 scripts/harden-server.sh     # önce: ne yapacağını gösterir, hiçbir şeyi değiştirmez
#   sudo scripts/harden-server.sh               # uygula
#   sudo /root/agentnetops-hardening-<zaman>/rollback.sh    # her şeyi geri al
#
# Uygulamadan sonra MEVCUT SSH oturumunu KAPATMADAN ikinci bir terminalde `ssh dose` ile girişi dene.
set -euo pipefail

TEAM_USERS="${TEAM_USERS:-bartu tunahan}"
LOCK_USERS="${LOCK_USERS:-omer}"            # kilitlenecek (silinmez) hesaplar
LAN_CIDR="${LAN_CIDR:-192.168.1.0/24}"      # acil durum SSH'ı için ev ağı
DRY_RUN="${DRY_RUN:-0}"
TS=$(date +%Y%m%d-%H%M%S)
BACKUP="/root/agentnetops-hardening-$TS"

say()  { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }
warn() { printf '\033[1;33m[uyarı] %s\033[0m\n' "$*"; }
run()  { if [[ "$DRY_RUN" == "1" ]]; then echo "   [kuru] $*"; else eval "$@"; fi; }
write_file() {  # yol, içerik
  if [[ "$DRY_RUN" == "1" ]]; then echo "   [kuru] $1 yazılacak:"; sed 's/^/      /' <<<"$2"; else printf '%s\n' "$2" > "$1"; fi
}

[[ $EUID -eq 0 ]] || { echo "root olarak çalıştır: sudo $0"; exit 1; }
[[ "$DRY_RUN" == "1" ]] && warn "KURU ÇALIŞTIRMA: hiçbir şey değiştirilmeyecek"

# ---------------------------------------------------------------- 0. ön kontroller ve yedek
say "Ön kontroller"
KEYS_OK=1
for u in $TEAM_USERS; do
  f="/home/$u/.ssh/authorized_keys"
  if [[ -s "$f" ]]; then echo "   $u: $(grep -cE '^(ssh-|ecdsa-|sk-)' "$f") anahtar"
  else warn "$u için SSH anahtarı yok ($f)"; KEYS_OK=0; fi
done
tailscale status >/dev/null 2>&1 && echo "   tailscale: bağlı ($(tailscale ip -4))" || warn "tailscale bağlı değil!"

if [[ "$DRY_RUN" != "1" ]]; then
  mkdir -p "$BACKUP"; chmod 700 "$BACKUP"
  cp -a /etc/ssh/sshd_config.d "$BACKUP/" 2>/dev/null || true
  ufw status verbose > "$BACKUP/ufw-onceki.txt" 2>&1 || true
  sysctl -a 2>/dev/null > "$BACKUP/sysctl-onceki.txt" || true
  for u in $LOCK_USERS; do id "$u" >/dev/null 2>&1 && getent passwd "$u" > "$BACKUP/passwd-$u.txt" && id -nG "$u" > "$BACKUP/groups-$u.txt"; done
  echo "   yedek: $BACKUP"
fi

# ---------------------------------------------------------------- 1. SSH
say "SSH sertleştirme"
PASS_LINE="PasswordAuthentication no"
if [[ $KEYS_OK -eq 0 ]]; then
  PASS_LINE="# PasswordAuthentication no   ← ekip üyelerinden birinin anahtarı yok; parola girişi ŞİMDİLİK açık"
  warn "Parola girişi kapatılmadı. Anahtarlar eklendikten sonra scripti tekrar çalıştır."
fi
# 00- öneki: sshd her ayarın İLK değerini kullanır; cloud-init'in 50- dosyasından önce okunur
write_file /etc/ssh/sshd_config.d/00-agentnetops-hardening.conf "# AgentNetOps sertleştirme ($TS). Geri almak için bu dosyayı sil, ssh'yi yeniden yükle.
PermitRootLogin no
$PASS_LINE
KbdInteractiveAuthentication no
PubkeyAuthentication yes
PermitEmptyPasswords no
AllowUsers $TEAM_USERS
MaxAuthTries 3
MaxSessions 10
LoginGraceTime 30
ClientAliveInterval 300
ClientAliveCountMax 2
X11Forwarding no
AllowAgentForwarding no
# local: VS Code Remote-SSH ve Grafana için LocalForward çalışır; sunucudan dışarı tünel (remote) kapalı
AllowTcpForwarding local
PermitTunnel no"
if [[ "$DRY_RUN" != "1" ]]; then
  sshd -t || { warn "sshd yapılandırması geçersiz, geri alınıyor"; rm -f /etc/ssh/sshd_config.d/00-agentnetops-hardening.conf; exit 1; }
  systemctl reload ssh 2>/dev/null || systemctl restart ssh
  echo "   etkin ayarlar:"; sshd -T 2>/dev/null | grep -E '^(permitrootlogin|passwordauthentication|maxauthtries|allowusers|x11forwarding|allowtcpforwarding) ' | sed 's/^/      /'
fi

# ---------------------------------------------------------------- 2. ekip dışı hesaplar
say "Ekip dışı hesaplar kilitleniyor (silinmez): $LOCK_USERS"
for u in $LOCK_USERS; do
  id "$u" >/dev/null 2>&1 || { echo "   $u yok, atlandı"; continue; }
  run "gpasswd -d $u sudo >/dev/null 2>&1 || true"
  run "gpasswd -d $u docker >/dev/null 2>&1 || true"
  run "usermod -L $u"                 # parola kilidi
  run "chage -E 0 $u"                 # hesap süresi doldu: anahtarla girişi de engeller
  run "usermod -s /usr/sbin/nologin $u"
  run "loginctl terminate-user $u 2>/dev/null || true"   # açık oturumları kapat
done

# ---------------------------------------------------------------- 3. güvenlik duvarı (UFW)
say "Güvenlik duvarı"
run "ufw default deny incoming"
run "ufw default allow outgoing"
# Yönlendirilen trafik serbest: Docker, containerlab ve libvirt kendi kurallarını yönetir; host'a gelen trafik kısıtlanır
run "ufw default allow routed"
run "ufw allow in on tailscale0 comment 'Tailscale: tum servisler yalniz tailnetten'"
run "ufw allow 41641/udp comment 'Tailscale dogrudan baglanti (WireGuard)'"
run "ufw allow in on virbr0 comment 'libvirt sanal makineleri DHCP-DNS'"
run "ufw limit proto tcp from $LAN_CIDR to any port 22 comment 'Acil durum: ev agindan SSH, yalniz anahtar, hiz sinirli'"
run "ufw logging low"
run "ufw --force enable"
[[ "$DRY_RUN" != "1" ]] && ufw status verbose | sed 's/^/   /'

# ---------------------------------------------------------------- 4. fail2ban
say "fail2ban (SSH kaba kuvvet koruması)"
if ! command -v fail2ban-client >/dev/null; then
  run "DEBIAN_FRONTEND=noninteractive apt-get install -y -q fail2ban"
fi
write_file /etc/fail2ban/jail.d/agentnetops.conf "[DEFAULT]
# Tailscale ağı (100.64.0.0/10) güvenilir: kendi kendimizi kilitlemeyelim
ignoreip = 127.0.0.1/8 ::1 100.64.0.0/10
bantime = 1h
findtime = 10m
maxretry = 5
backend = systemd

[sshd]
enabled = true"
run "systemctl enable --now fail2ban"
run "systemctl restart fail2ban"

# ---------------------------------------------------------------- 5. çekirdek ağ ayarları (yalnız host; lab ad alanları etkilenmez)
say "Çekirdek ağ sertleştirmesi"
write_file /etc/sysctl.d/90-agentnetops-hardening.conf "# AgentNetOps ($TS). ip_forward=1 kalır (Docker/containerlab gerektirir).
net.ipv4.conf.all.send_redirects = 0
net.ipv4.conf.default.send_redirects = 0
net.ipv4.conf.all.accept_redirects = 0
net.ipv4.conf.default.accept_redirects = 0
net.ipv6.conf.all.accept_redirects = 0
net.ipv6.conf.default.accept_redirects = 0
net.ipv4.conf.all.accept_source_route = 0
net.ipv6.conf.all.accept_source_route = 0
net.ipv4.conf.all.rp_filter = 2
net.ipv4.conf.default.rp_filter = 2
net.ipv4.conf.all.log_martians = 1
net.ipv4.icmp_echo_ignore_broadcasts = 1
net.ipv4.icmp_ignore_bogus_error_responses = 1
net.ipv4.tcp_syncookies = 1
kernel.kptr_restrict = 2
kernel.dmesg_restrict = 1
fs.protected_symlinks = 1
fs.protected_hardlinks = 1"
run "sysctl --system >/dev/null"

# ---------------------------------------------------------------- 6. güncellemeler
say "Otomatik güvenlik güncellemeleri"
run "systemctl enable --now unattended-upgrades >/dev/null 2>&1 || true"
systemctl is-enabled unattended-upgrades 2>/dev/null | sed 's/^/   unattended-upgrades: /' || true

# ---------------------------------------------------------------- 7. geri alma scripti
if [[ "$DRY_RUN" != "1" ]]; then
  cat > "$BACKUP/rollback.sh" <<EOF
#!/usr/bin/env bash
# $TS sertleştirmesini geri alır
set -x
rm -f /etc/ssh/sshd_config.d/00-agentnetops-hardening.conf && (systemctl reload ssh || systemctl restart ssh)
ufw --force disable
rm -f /etc/sysctl.d/90-agentnetops-hardening.conf && sysctl --system >/dev/null
rm -f /etc/fail2ban/jail.d/agentnetops.conf && systemctl restart fail2ban || true
EOF
  for u in $LOCK_USERS; do
    id "$u" >/dev/null 2>&1 || continue
    shell=$(cut -d: -f7 "$BACKUP/passwd-$u.txt")
    groups=$(tr ' ' ',' < "$BACKUP/groups-$u.txt")
    echo "usermod -U $u; chage -E -1 $u; usermod -s $shell $u; usermod -G $groups $u" >> "$BACKUP/rollback.sh"
  done
  chmod 700 "$BACKUP/rollback.sh"
fi

say "Bitti"
cat <<EOF
  1. Bu oturumu KAPATMADAN yeni bir terminalde dene:  ssh dose   (Tailscale üzerinden)
  2. Grafana/VS Code için LocalForward çalışıyor mu kontrol et (http://localhost:3000).
  3. Sorun olursa:  sudo $BACKUP/rollback.sh
  4. Tailscale yönetim panelinde: ACL politikasını uygula ve bu makinede "Disable key expiry" (docs/guvenlik.md).
EOF
