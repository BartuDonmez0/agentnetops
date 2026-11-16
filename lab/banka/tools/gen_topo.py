"""lab/banka/topology.clab.yml'ı intent.yaml'dan üretir (cihazlar, switch VLAN'ları, uç sistem adres ve servisleri)."""

import sys
from pathlib import Path

import yaml

B = sys.argv[1]
it = yaml.safe_load(open(f"{B}/intent.yaml"))
WAF_IMG = "owasp/modsecurity-crs@sha256:873ce68a658d2e3b61484a8a24d215f7d15456e7ce5aec5e7114bf000d743365"
MT = "ghcr.io/hellt/network-multitool@sha256:a8d96c19e593e227d7b16d320a04256ba00434028f0adb9f7da206bf098c7140"
out = []
w = out.append
w("""# Banka A kurumsal ağı (lab/banka/intent.yaml'dan üretilir; elle düzenleme yapılmaz)
# İnternet/IX + 3 operatör PE + çift internet kenarı + çevre firewall + çift çekirdek + kampüs ve veri merkezi
# firewall'ları + WAN toplama + Ankara/İzmir şubeleri + Ankara felaket kurtarma merkezi.
# Kurulum: scripts/lab.sh reset (runtime/ çalışma kopyalarını configs/'dan tazeler, sonra deploy)
# Cihazların startup-config'i runtime/configs/<cihaz>/: write memory oraya yazar, reload oradan okur.
# Cihaz imajı: docker build -t agentnetops/frr-sec:10.2.1 lab/banka/images/frr-sec

name: banka

mgmt:
  network: clab-banka
  ipv4-subnet: 172.20.40.0/24

topology:
  defaults:
    kind: linux
  kinds:
    linux:
      image: quay.io/frrouting/frr:10.2.1

  nodes:""")
fw = it["firewalls"]
xfrm: dict[str, list[tuple[str, str, int, str]]] = {}  # cihaz → (tünel arayüzü, taşıma arayüzü, if_id, taşıma IP)
ips = {l[m]: l[f"{m}_ip"] for l in it["links"] for m in ("a", "b")}
for link in it["links"]:
    t = link.get("tunnel")
    if t:
        for me in ("a", "b"):
            node, ifc = link[me].split(":")
            under = t[f"{me}_underlay"]
            xfrm.setdefault(node, []).append((ifc, under, t["if_id"], ips[f"{node}:{under}"]))
subifs: dict[str, list[tuple[str, int]]] = {}
for link in it["links"]:
    if link.get("vlan"):
        node, ifc = link["a"].split(":")
        parent, vid = ifc.split(".")
        if (parent, int(vid)) not in subifs.get(node, []):
            subifs.setdefault(node, []).append((parent, int(vid)))
ha_devs = {d for p in it.get("ha", []) for d in (p["active"], p["standby"])}
oob, aaa = it.get("oob", {}), it.get("aaa", {})
v6 = it.get("ipv6", {})
v6_devs = {ep.split(":")[0] for l in v6.get("links", []) for ep in (l["a"], l["b"])}
v6_host: dict[str, tuple[str, str, str]] = {}   # uç sistem → (arayüz, adres, ağ geçidi)
for l in v6.get("links", []):
    for me, other in (("a", "b"), ("b", "a")):
        node, ifc = l[me].split(":")
        if node in it["hosts"] and node not in v6_host:
            v6_host[node] = (ifc, l[f"{me}_ip"], l[f"{other}_ip"])
for h, (ifc, ip, _) in list(v6_host.items()):   # HA segmenti: ağ geçidi VRRP'nin IPv6 sanal adresi
    if it["hosts"][h].get("gateway_ip"):
        v6_host[h] = (ifc, ip, next(iter(v6.get("vrrp", {}).values())).split("/")[0])
for d in it["devices"]:
    w(f"    {d}:")
    w("      image: agentnetops/frr-sec:10.2.1")   # FRR + nftables + tcpdump + strongSwan + keepalived
    w("      binds:")
    w(f"        - runtime/configs/{d}/frr.conf:/etc/frr/frr.conf")   # startup-config (write memory buraya)
    mpls = it["devices"][d].get("role", "").startswith("isp-mpls")
    w(f"        - configs/{'daemons-mpls' if mpls else 'daemons'}:/etc/frr/daemons:ro")
    w("        - configs/vtysh.conf:/etc/frr/vtysh.conf:ro")
    if d in fw:
        w(f"        - runtime/configs/{d}/nftables.nft:/etc/nftables.nft")
        w("        - configs/ulogd.conf:/etc/ulogd.conf:ro")   # drop logları: NFLOG → ulogd → cihaz log çıktısı
    if d in ha_devs:   # HA: VRRP (keepalived) + oturum senkronu (conntrackd)
        w(f"        - configs/{d}/keepalived.conf:/etc/keepalived/keepalived.conf:ro")
        w(f"        - configs/{d}/conntrackd.conf:/etc/conntrackd/conntrackd.conf:ro")
        w("        - configs/ha.sh:/etc/keepalived/ha.sh:ro")
        w("        - configs/ospf-ok.sh:/etc/keepalived/ospf-ok.sh:ro")
    if d in xfrm:
        w(f"        - configs/{d}/swanctl.conf:/etc/swanctl/conf.d/banka.conf:ro")
        w(f"        - runtime/secrets/{d}.conf:/etc/swanctl/conf.d/secrets.conf:ro")   # lab kurulurken üretilir
    managed = it["devices"][d].get("managed", True)
    if managed and aaa:   # yönetim: sshd → PAM → RADIUS (OOB cihazı mgmt VRF'inden, şube cihazı bant içinden)
        w("        - configs/aaa/sshd_config:/etc/ssh/sshd_config:ro")
        w("        - configs/aaa/banner:/etc/ssh/banner:ro")
        w("        - configs/aaa/pam-sshd:/etc/pam.d/sshd:ro")
        w("        - configs/aaa/radius-pam:/usr/local/sbin/radius-pam:ro")
        where = "oob" if d in oob.get("members", {}) else "inband"
        w(f"        - configs/aaa/radius-{where}.conf:/etc/raddb/client.conf:ro")
        w("        - runtime/secrets/radius.secret:/etc/raddb/secret:ro")
        w(f"        - runtime/secrets/{aaa['break_glass']}.hash:/etc/ssh/{aaa['break_glass']}.hash:ro")
    w("      exec:")
    # Gerçek cihazdaki gibi syslog: FRR ve ulogd /dev/log'a yazar, syslogd cihazın log çıktısına aktarır
    # (docker logs → Alloy → Loki). FRR süreçleri arka planda (daemon) çalıştığından "log stdout" görünmez.
    if it["devices"][d].get("managed", True):   # kurum cihazları logu yerelde tutar ve SIEM'e gönderir
        w("        - syslogd -l 6 -L -R 10.99.0.130:514 -O /proc/1/fd/1")   # notice ve üstü (info gürültüsü yok)
    else:
        w("        - syslogd -l 6 -O /proc/1/fd/1")
    w("        - ip route del default dev eth0")
    if d in v6_devs:   # IPv6 yönlendirme (çift yığın kenar)
        w("        - sysctl -w net.ipv6.conf.all.forwarding=1")
    if d in oob.get("members", {}):   # yönetim portu ayrı VRF'te: veri düzleminde yönetim ağına rota yok
        w(f"        - ip link add {oob['vrf']} type vrf table 1000")
        w(f"        - ip link set {oob['vrf']} up")
        w(f"        - ip link set {oob['interface']} master {oob['vrf']}")
        w(f"        - ip addr add {oob['members'][d]}/{oob['subnet'].split('/')[1]} dev {oob['interface']}")
        w(f"        - ip link set {oob['interface']} up")
    if mpls:   # MPLS etiket tablosu ve çekirdek arayüzlerinde etiketli paket kabulü (cihazın ağ ad alanında)
        w("        - sysctl -w net.mpls.platform_labels=100000")
        for link in it["links"]:
            for ep in (link["a"], link["b"]):
                if ep.startswith(d + ":") and link["protocol"] == "mpls":
                    w(f"        - sysctl -w net.mpls.conf.{ep.split(':')[1]}.input=1")
        for vpn in it.get("l3vpn", []):
            if d in vpn["ce"]:
                w(f"        - ip link add {vpn['vrf']} type vrf table 100")
                w(f"        - ip link set {vpn['vrf']} up")
                for link in it["links"]:
                    for ep in (link["a"], link["b"]):
                        if ep.startswith(d + ":") and link["protocol"] == "l3vpn":
                            w(f"        - ip link set {ep.split(':')[1]} master {vpn['vrf']}")
    for parent, vid in subifs.get(d, []):
        w(f"        - ip link add link {parent} name {parent}.{vid} type vlan id {vid}")
        w(f"        - ip link set {parent}.{vid} up")
    for ifc, under, n, local in xfrm.get(d, []):
        w(f"        - ip link add {ifc} type xfrm dev {under} if_id {n}")
        w(f"        - ip link set {ifc} up")
        # Recursive routing koruması: tünel paketleri (kaynak = taşıma IP) yalnız kendi taşıma hattından çıkar;
        # varsayılan rota yok sayılır, hat yoksa paket düşer ve OSPF yedek tünele geçer
        w(f"        - ip rule add from {local} lookup main suppress_prefixlength 0 pref {100 + 2 * n}")
        w(f"        - ip rule add from {local} unreachable pref {101 + 2 * n}")
    if d in xfrm:
        w("        - ipsec start")
        w('        - sh -c "sleep 3; swanctl --load-all --noprompt"')
    if d in fw:
        w("        - ulogd -d -c /etc/ulogd.conf")
        w("        - nft -f /etc/nftables.nft")
    if managed and aaa:
        bg = aaa["break_glass"]
        w("        - ssh-keygen -A -q")
        for u in [*aaa["users"], bg]:   # hesap yerelde parolasız (RADIUS doğrular); acil hesabın özeti kasadan
            w(f'        - sh -c "adduser -D -s /bin/sh {u} && addgroup {u} frrvty"')
        w(f'        - sh -c "echo {bg}:$(cat /etc/ssh/{bg}.hash) | chpasswd -e"')
        if d in oob.get("members", {}):
            w(f"        - ip vrf exec {oob['vrf']} /usr/sbin/sshd.pam -o ListenAddress={oob['members'][d]}")
        else:   # bant içi: yalnız loopback (zebra adresi atayana kadar bekle)
            lo = it["devices"][d]["loopback"]
            w(f'        - sh -c "for i in $(seq 50); do ip -4 addr show lo | grep -q {lo} && break; sleep 0.2; done;'
              f' /usr/sbin/sshd.pam -o ListenAddress={lo}"')
    if d in ha_devs:
        # senkron soketi HA hattının adresine bağlanır: zebra adresi atayana kadar bekle
        w("        - sh -c \"for i in $(seq 50); do ip -4 addr show eth7 | grep -q inet && break; sleep 0.2; done;"
          " conntrackd -d -C /etc/conntrackd/conntrackd.conf\"")
        w("        - keepalived -f /etc/keepalived/keepalived.conf")
for sw, spec in it["switches"].items():
    w(f"    {sw}:")
    w(f"      image: {'agentnetops/sw:1' if spec.get('dot1x') else MT}")
    if spec.get("dot1x"):
        w("      binds:")
        w("        - configs/aaa/dot1x-action:/usr/local/sbin/dot1x-action:ro")
        for port in spec["dot1x"]:
            w(f"        - runtime/secrets/{sw}-{port}.hostapd.conf:/etc/hostapd/{port}.conf:ro")
    w("      exec:")
    ports = spec.get("ports")
    if ports:
        w("        - ip link add br0 type bridge vlan_filtering 1")
        for p in ports:
            w(f"        - ip link set {p} master br0")
        for p, ps in ports.items():
            w(f"        - bridge vlan del dev {p} vid 1")
            if ps["mode"] == "trunk":
                for v in ps["vlans"]:
                    w(f"        - bridge vlan add dev {p} vid {v}")
            else:
                w(f"        - bridge vlan add dev {p} vid {ps['vlan']} pvid untagged")
    else:   # VLAN'sız köprü (Wi-Fi AP: kablosuz istemciyi erişim portuna köprüler)
        w("        - ip link add br0 type bridge")
        for c in it["cabling"]:
            for end in (c["a"], c["b"]):
                if end.startswith(sw + ":"):
                    w(f"        - ip link set {end.split(':')[1]} master br0")
    if sw in oob.get("members", {}):   # switch'in yönetim adresi (802.1X için RADIUS istemcisi)
        w(f"        - ip addr add {oob['members'][sw]}/{oob['subnet'].split('/')[1]} dev {oob['interface']}")
        w(f"        - ip link set {oob['interface']} up")
    w("        - ip link set br0 up")
    for port in spec.get("dot1x", []):   # kilitli port: yalnız 802.1X'te doğrulanan MAC'ler geçer
        w(f"        - bridge link set dev {port} locked on learning off")
        w(f"        - hostapd -B -P /run/hostapd-{port}.pid /etc/hostapd/{port}.conf")
        w(f"        - hostapd_cli -B -a /usr/local/sbin/dot1x-action -p /var/run/hostapd -i {port}")
gw = {}
for link in it["links"]:
    for me, other in (("a", "b"), ("b", "a")):
        node, ifc = link[me].split(":")
        if node in it["hosts"]:
            gw[node] = (ifc, link[f"{me}_ip"], link["subnet"].split("/")[1], link[f"{other}_ip"])
for h, info in it["hosts"].items():
    ifc, ip, pl, gwip = gw[h]
    gwip = info.get("gateway_ip", gwip)       # HA segmenti: ağ geçidi VRRP sanal IP'si
    port = info.get("service")
    runs = info.get("runs", [])
    if info.get("image") == "waf":   # resmi OWASP imajı: nginx + ModSecurity v3 + Core Rule Set, ortam değişkeniyle
        w(f"    {h}:")
        w(f"      image: {WAF_IMG}")
        w("      user: root")
        w("      env:")
        # İmaj 80/443'te dinlemeyi reddeder: WAF 8080/8443'te dinler, genel 80/443'ü çevre firewall'u DNAT eder
        for k, v in {"PORT": "8080", "SSL_PORT": "8443", "SERVER_NAME": info["tls"]["names"][0],
                     "BACKEND": "https://198.51.100.18:8443", "NGINX_ALWAYS_TLS_REDIRECT": "on",
                     "SSL_PROTOCOLS": "TLSv1.2 TLSv1.3", "BLOCKING_PARANOIA": "1", "ANOMALY_INBOUND": "5",
                     "MODSEC_AUDIT_LOG": "/dev/stdout", "LOGLEVEL": "warn"}.items():
            w(f"        {k}: \"{v}\"")
        w("      binds:")
        w(f"        - runtime/pki/{h}.crt:/etc/nginx/conf/server.crt:ro")
        w(f"        - runtime/pki/{h}.key:/etc/nginx/conf/server.key:ro")
        w("      exec:")
        w(f"        - ip addr add {ip}/{pl} dev {ifc}")
        w("        - ip route del default")
        w(f"        - ip route add default via {gwip} dev {ifc}")
        if h in v6_host:   # IPv6: adres, ağ geçidi (VRRP sanal adresi) ve nginx'in IPv6'da da dinlemesi
            _, ip6, gw6 = v6_host[h]
            w(f"        - ip -6 addr add {ip6}/64 dev {ifc}")
            w(f"        - ip -6 route add default via {gw6} dev {ifc}")
            conf = "/etc/nginx/conf.d/default.conf"   # imaj bu dosyayı açılışta şablondan üretir: önce bekle
            six = ("sed -i -e 's/listen 8080 default_server;/& listen [::]:8080 default_server;/'"
                   " -e 's/listen 8443 ssl;/& listen [::]:8443 ssl;/'")
            w(f'        - sh -c "for i in $(seq 50); do grep -q \'listen 8443 ssl\' {conf} && break; sleep 0.2; done;'
              f' {six} {conf}; nginx -s reload"')
        continue
    w(f"    {h}:")
    img = ("agentnetops/aaa:1" if "radius" in runs else "agentnetops/svc:1" if set(runs) & {"dns", "ntp"}
           else "agentnetops/pc:1" if info.get("dot1x") else MT)
    w(f"      image: {img}")
    binds = []
    if port:   # servis portu: nginx yalnız bu portu dinler (gerçek uygulamanın portunu temsil eder)
        Path(f"{B}/configs/hosts").mkdir(parents=True, exist_ok=True)
        ssl = (" ssl;\n        ssl_certificate /etc/pki/server.crt;\n        ssl_certificate_key /etc/pki/server.key;"
               "\n        ssl_protocols TLSv1.2 TLSv1.3;") if info.get("tls") else " default_server;"
        Path(f"{B}/configs/hosts/{h}.conf").write_text(
            f"pid /tmp/nginx.pid;\nevents {{}}\nhttp {{\n    server {{\n        listen {port}{ssl}\n"
            f"        location / {{ return 200 '{h} ok\\n'; }}\n    }}\n}}\n")
        binds.append(f"configs/hosts/{h}.conf:/etc/nginx/conf.d/default.conf:ro")
        if info.get("tls"):
            binds += [f"runtime/pki/{h}.crt:/etc/pki/server.crt:ro", f"runtime/pki/{h}.key:/etc/pki/server.key:ro"]
    if h in ("dis-web", "pc-personel"):   # istemciler iç CA'ya güvenir (internetteki müşteri ve personel tarayıcısı)
        binds.append("runtime/pki/ca.crt:/etc/pki/ca.crt:ro")
    if set(runs) & {"dns", "ntp"}:
        binds += [f"configs/hosts/{h}-unbound.conf:/etc/unbound/unbound.conf:ro",
                  f"configs/hosts/{h}-chrony.conf:/etc/chrony/chrony.conf:ro"]
    if info.get("dot1x"):   # 802.1X istemcisi: makine sertifikası (iç CA), wpa_supplicant
        binds += [f"configs/hosts/{h}-wpa.conf:/etc/wpa_supplicant/wpa_supplicant.conf:ro",
                  "configs/hosts/dot1x-supplicant:/usr/local/sbin/dot1x-supplicant:ro",
                  f"runtime/pki/{h}-8021x.crt:/etc/pki/8021x.crt:ro",
                  f"runtime/pki/{h}-8021x.key:/etc/pki/8021x.key:ro"]
    if "pam" in runs:   # PAM kasası: cihaz hesaplarının parolaları (lab kurulurken üretilir)
        binds += ["configs/aaa/yonet:/usr/local/bin/yonet:ro",
                  "configs/aaa/kasa-askpass:/usr/local/bin/kasa-askpass:ro"]
        binds += [f"runtime/secrets/{u}.pass:/run/secrets/{u}:ro" for u in [*aaa["users"], aaa["break_glass"]]]
    if "radius" in runs:   # FreeRADIUS: site, EAP-TLS, istemciler ve kullanıcılar (son ikisi git dışı)
        binds += ["configs/aaa/site-banka:/etc/raddb/sites-enabled/banka:ro",
                  "configs/aaa/eap:/etc/raddb/mods-available/eap:ro",
                  "runtime/secrets/aaa-clients:/etc/raddb/clients.conf:ro",
                  "runtime/secrets/aaa-users:/etc/raddb/mods-config/files/authorize:ro",
                  f"runtime/pki/{h}.crt:/etc/raddb/certs/aaa.crt:ro",
                  f"runtime/pki/{h}.key:/etc/raddb/certs/aaa.key:ro",
                  "runtime/pki/ca.crt:/etc/raddb/certs/ca.crt:ro"]
    if binds:
        w("      binds:")
        for b in binds:
            w(f"        - {b}")
    w("      exec:")
    w(f"        - ip addr add {ip}/{pl} dev {ifc}")
    w("        - ip route del default")
    w(f"        - ip route add default via {gwip} dev {ifc}")
    if h in v6_host:
        _, ip6, gw6 = v6_host[h]
        w(f"        - ip -6 addr add {ip6}/64 dev {ifc}")
        w(f"        - ip -6 route add default via {gw6} dev {ifc}")
    srv = oob.get("servers", {}).get(h)
    if srv:   # OOB'deki ikinci arayüz (yönlendirme yok: jump iki ağ arasında paket geçirmez)
        w(f"        - ip addr add {srv['address']}/{oob['subnet'].split('/')[1]} dev {srv['iface']}")
        w(f"        - ip link set {srv['iface']} up")
        w("        - sysctl -w net.ipv4.ip_forward=0")
    if info.get("dot1x"):
        w(f'        - sh -c "dot1x-supplicant {ifc} >/dev/null 2>&1 &"')
    if port:
        w("        - nginx -c /etc/nginx/conf.d/default.conf")
    if h != "dis-web":   # iç uç sistemler iç DNS'i kullanır (Docker'ın gömülü DNS'i değil)
        w('        - sh -c "echo nameserver 10.98.0.10 > /etc/resolv.conf"')
        w('        - sh -c "echo search banka.local >> /etc/resolv.conf"')
    if "dns" in runs:
        w("        - unbound -c /etc/unbound/unbound.conf")
    if "ntp" in runs:
        w("        - mkdir -p /var/log/chrony")
        w("        - chronyd -x -f /etc/chrony/chrony.conf")
    if "radius" in runs:   # paketin örnek siteleri kapalı (aynı portu dinler); doğrulama sonuçları loga (parola yok)
        w("        - rm -f /etc/raddb/sites-enabled/default /etc/raddb/sites-enabled/inner-tunnel")
        w("        - sed -i 's/^\\tauth = no/\\tauth = yes/' /etc/raddb/radiusd.conf")
        w('        - sh -c "radiusd -f -l stdout >/proc/1/fd/1 2>&1 &"')
    if "syslog" in runs:   # SIEM alıcısı: udp/514'e gelen syslog'u kendi log çıktısına (→ Loki) ve dosyaya yazar
        w('        - sh -c "socat -u UDP4-RECV:514,reuseaddr OPEN:/proc/1/fd/1 >/dev/null 2>&1 &"')
w("\n  links:")
for link in it["links"]:
    if link.get("via") or link.get("tunnel"):
        continue
    note = f" · {link['carrier']}" if link.get("carrier") else ""
    w(f'    - endpoints: ["{link["a"]}", "{link["b"]}"]')
    w(f"      mtu: {link.get('mtu', 1500)}   # {link['subnet']}{note}")
for c in it["cabling"]:
    w(f'    - endpoints: ["{c["a"]}", "{c["b"]}"]')
    w(f"      mtu: 1500   # L2 {c['mode']}")
open(f"{B}/topology.clab.yml", "w").write("\n".join(out) + "\n")
print("ok", len(it["devices"]) + len(it["switches"]) + len(it["hosts"]), "düğüm")
