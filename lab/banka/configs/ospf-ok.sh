#!/bin/sh
# keepalived izleme betiği: VRRP'yi yönlendirme sağlığına bağlar. OSPF Full olmak yetmez; iletim tablosu
# hazır olmalı: varsayılan rota dış taraftan (eth1/eth2), iç ağ rotası iç taraftan (eth4/eth5) çekirdekte.
# Hazır değilse cihaz sanal IP'leri alamaz (geri dönüşte trafik kara deliğe düşmez).
ip route show default | grep -qE "dev eth[12]" && ip route get 10.20.10.10 2>/dev/null | grep -qE "dev eth[45]"
