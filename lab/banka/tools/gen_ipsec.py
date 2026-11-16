"""IPsec (strongSwan swanctl) yapılandırmasını intent.yaml'daki tünellerden üretir.

    python lab/banka/tools/gen_ipsec.py lab/banka              # configs/<cihaz>/swanctl.conf (anahtarsız, depoda)
    python lab/banka/tools/gen_ipsec.py lab/banka --secrets    # runtime/secrets/<cihaz>.conf (rastgele PSK, git dışı)

Route-based IPsec: her tünel bir XFRM arayüzü (ipsecN, if_id N); trafik seçicileri 0.0.0.0/0, hangi trafiğin
tünele gireceğine yönlendirme (OSPF) karar verir. IKEv2, AES-GCM-256 / PRF SHA-384 / ECP-384, DPD 5 sn.
MOBIKE kapalı: açık olursa taşıma hattı kopunca IKE SA başka bir yola (laboratuvarda yönetim ağı) kayar ve tünel
ölmesi gerekirken yaşar; yedek hatta geçiş olmaz.
Ön paylaşımlı anahtar her tünel için ayrı ve rastgeledir; depoya girmez (gerçek ortamda sertifika / PKI).
"""

import secrets
import sys
from pathlib import Path

import yaml

B = Path(sys.argv[1])
it = yaml.safe_load((B / "intent.yaml").read_text())
links = it["links"]


def ip_of(node: str, iface: str) -> str:
    for l in links:
        for me in ("a", "b"):
            if l[me] == f"{node}:{iface}":
                return l[f"{me}_ip"]
    raise KeyError(f"{node}:{iface}")


tunnels = []
for l in links:
    t = l.get("tunnel")
    if not t:
        continue
    a, ai = l["a"].split(":")
    b, bi = l["b"].split(":")
    n = t["if_id"]
    tunnels.append({"n": n, "ends": [(a, ai, ip_of(a, t["a_underlay"]), b, ip_of(b, t["b_underlay"])),
                                      (b, bi, ip_of(b, t["b_underlay"]), a, ip_of(a, t["a_underlay"]))]})

per_dev: dict[str, list] = {}
for t in tunnels:
    for dev, ifc, local, peer, remote in t["ends"]:
        per_dev.setdefault(dev, []).append((t["n"], ifc, local, peer, remote))

if "--secrets" in sys.argv:
    out = B / "runtime" / "secrets"
    out.mkdir(parents=True, exist_ok=True)
    psk = {t["n"]: secrets.token_urlsafe(32) for t in tunnels}
    for dev, items in per_dev.items():
        body = ["# lab kurulurken üretildi; depoya girmez", "secrets {"]
        for n, _, local, _, remote in sorted(items):
            body += [f"  ike-t{n} {{", f"    id-1 = {local}", f"    id-2 = {remote}", f'    secret = "{psk[n]}"', "  }"]
        body.append("}")
        f = out / f"{dev}.conf"
        f.write_text("\n".join(body) + "\n")
        f.chmod(0o644)    # container içindeki charon (root) okur; dizin git dışında
    print(f"{len(tunnels)} tünel, {len(per_dev)} cihaz için anahtar üretildi")
    sys.exit(0)

for dev, items in per_dev.items():
    body = [f"# {dev}: route-based IPsec (XFRM). Anahtarlar ayrı dosyada (secrets.conf, lab kurulurken üretilir).",
            "connections {"]
    for n, ifc, local, peer, remote in sorted(items):
        body += [
            f"  t{n} {{",
            f"    # {ifc} ↔ {peer}",
            "    version = 2",
            f"    local_addrs = {local}",
            f"    remote_addrs = {remote}",
            "    proposals = aes256gcm16-prfsha384-ecp384",
            "    dpd_delay = 5s",
            "    mobike = no                  # SA başka yola (ör. yönetim ağı) taşınmaz; hat koparsa tünel düşer",
            "    rekey_time = 4h",
            "    keyingtries = 0              # taşıma yolu (ör. operatör VPN'i) hazır olana kadar denemeye devam",
            "    local {", "      auth = psk", f"      id = {local}", "    }",
            "    remote {", "      auth = psk", f"      id = {remote}", "    }",
            "    children {",
            f"      t{n} {{",
            "        local_ts = 0.0.0.0/0",
            "        remote_ts = 0.0.0.0/0",
            f"        if_id_in = {n}",
            f"        if_id_out = {n}",
            "        esp_proposals = aes256gcm16-ecp384",
            "        rekey_time = 1h",
            "        start_action = start",
            "        dpd_action = restart",
            "        close_action = start",
            "      }",
            "    }",
            "  }",
        ]
    body.append("}")
    (B / "configs" / dev / "swanctl.conf").write_text("\n".join(body) + "\n")
print(f"{len(tunnels)} tünel, {len(per_dev)} cihaz için swanctl.conf yazıldı")
