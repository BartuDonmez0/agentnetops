# AAA sunucusu (OOB yönetim ağında): FreeRADIUS. Cihaz girişleri (PAP, pam_radius), oturum kayıtları
# (accounting) ve kablolu 802.1X (EAP-TLS, iç CA). Uç sistem imajının üstüne kurulur; tanı araçları aynı kalır.
FROM ghcr.io/hellt/network-multitool@sha256:a8d96c19e593e227d7b16d320a04256ba00434028f0adb9f7da206bf098c7140
RUN apk add --no-cache freeradius freeradius-eap freeradius-utils
