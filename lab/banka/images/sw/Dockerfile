# Erişim switch'i: Linux köprüsü (VLAN filtreleme, kilitli port) + kablolu 802.1X kimlik doğrulayıcı (hostapd,
# wired sürücü). Port kilidi (bridge link ... locked) iproute2 6.0+ ister: güncel Alpine tabanı.
FROM alpine:3.20
RUN apk add --no-cache hostapd iproute2 tcpdump bash
# Ana süreç: switch işlevi çekirdekte (köprü) ve hostapd'da; container açık kalır
CMD ["sleep", "infinity"]
