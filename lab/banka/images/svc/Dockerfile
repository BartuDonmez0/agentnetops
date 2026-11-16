# Veri merkezi altyapı servisleri: iç DNS (unbound), NTP (chrony), SIEM syslog alıcısı (socat).
# Uç sistem imajının (network-multitool) üstüne kurulur; tanı araçları aynı kalır.
FROM ghcr.io/hellt/network-multitool@sha256:a8d96c19e593e227d7b16d320a04256ba00434028f0adb9f7da206bf098c7140
RUN apk add --no-cache unbound chrony
