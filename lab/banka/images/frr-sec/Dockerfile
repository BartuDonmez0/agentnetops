# Banka lab'ındaki tüm FRR cihazları: yönlendirme (FRR), firewall (nftables, conntrack), IPsec (strongSwan),
# HA (keepalived VRRP, conntrackd), yönetim (OOB VRF'inde sshd; PAM → RADIUS ile AAA) ve gerçek cihazdaki gibi
# tanı araçları (tcpdump, mtr, iperf3, dig, curl). Alpine'de pam_radius paketi yok: RADIUS adımını pam_exec +
# radclient (freeradius-utils) yapar.
FROM quay.io/frrouting/frr:10.2.1
RUN apk add --no-cache nftables conntrack-tools strongswan keepalived tcpdump mtr iperf3 bind-tools curl \
    iproute2 ethtool less vim nano htop tree bash-completion ulogd iftop nmap netcat-openbsd socat \
    openssh-server-pam linux-pam freeradius-utils
