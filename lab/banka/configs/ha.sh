#!/bin/sh
# keepalived durum betiği (conntrack-tools primary-backup örneğine göre): aktif olan cihaz eş cihazdan gelen
# oturumları (dış önbellek) çekirdeğe yazar; pasif olan kendi tablosunu eşe gönderir.
# Yönlendirme VRRP'yi izler: pasif cihaz transit trafik çekmez (RFC 6987 max-metric) ve sanal IP segmentlerini
# (stub ağlar, max-metric'ten etkilenmez) en pahalı maliyetle ilan eder. Gelen trafik ile sanal IP aynı cihazda
# kalır; asimetrik yol DNAT ve oturum durumunu kırmaz. Aktif olunca maliyetler startup yapılandırmasına döner.
CT="conntrackd -C /etc/conntrackd/conntrackd.conf"
VIPIF=$(grep -o "dev eth[0-9]*" /etc/keepalived/keepalived.conf | cut -d" " -f2 | sort -u)
cost() { awk -v i="$1" '$1 == "interface" { c = ($2 == i) } c && /ip ospf cost/ { print $4; exit }' /etc/frr/frr.conf; }
ospf() {   # $1: "aktif" | "pasif"
  set -- "$1" "configure terminal" -c "router ospf"
  if [ "$1" = aktif ]; then a="no max-metric router-lsa administrative"; else a="max-metric router-lsa administrative"; fi
  args="-c \"$2\" -c \"router ospf\" -c \"$a\" -c exit"
  for i in $VIPIF; do
    c=65535; [ "$1" = aktif ] && c=$(cost "$i")
    args="$args -c \"interface $i\" -c \"ip ospf cost ${c:-10}\" -c exit"
  done
  eval vtysh "$args" >/dev/null
}
case "$1" in
  master) $CT -c; $CT -f; $CT -R; $CT -B; ospf aktif; logger -t ha "VRRP MASTER: oturumlar devralındı, OSPF aktif" ;;
  backup) ospf pasif; $CT -t; $CT -n; logger -t ha "VRRP BACKUP: OSPF pasif (max-metric)" ;;
  fault)  ospf pasif; $CT -t; logger -t ha "VRRP FAULT: OSPF pasif (max-metric)" ;;
esac
