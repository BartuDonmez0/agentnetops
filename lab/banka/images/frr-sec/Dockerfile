# Banka lab'ındaki tüm FRR cihazları: yönlendirme (FRR), firewall (nftables, conntrack), IPsec (strongSwan),
# HA (keepalived VRRP, conntrackd) ve gerçek cihazdaki gibi tanı araçları (tcpdump, mtr, iperf3, dig, curl)
FROM quay.io/frrouting/frr:10.2.1
RUN apk add --no-cache nftables conntrack-tools strongswan keepalived tcpdump mtr iperf3 bind-tools curl \
    iproute2 ethtool less vim nano htop tree bash-completion ulogd iftop nmap netcat-openbsd socat
