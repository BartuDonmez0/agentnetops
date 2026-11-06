"""İç OSPF yönlendiricilerinin frr.conf'unu intent.yaml'dan üretir (edge, operatör ve fw-dis elle yazılır)."""

import re
import sys

import yaml

B = sys.argv[1]
it = yaml.safe_load(open(f"{B}/intent.yaml"))
D = it["defaults"]
GEN = ["core1", "core2", "fw-ic", "fw-dc", "wan1", "wan2", "sube-ank", "sube-izm", "sube-brs", "avm-rtr",
       "dr-rtr"]
SHORT = {"Türk Telekom": "TT", "Vodafone": "VF", "Turkcell": "TC"}


def desc(peer: str, carrier: str | None, vlan: int | None) -> str:
    d = peer.upper()
    if carrier:
        op = next((v for k, v in SHORT.items() if carrier.startswith(k)), "")
        kind = ("METRO" if "Metro" in carrier else "4G-YEDEK" if "4G yedek" in carrier else "4G" if "4G" in carrier
                else "DCI" if "DCI" in carrier else "")
        d += "-" + "-".join(x for x in (op, kind) if x)
    if vlan:
        d += f"-VLAN{vlan}"
    return d


for dev in GEN:
    info = it["devices"][dev]
    ifs = []
    for link in it["links"]:
        for me, other in (("a", "b"), ("b", "a")):
            node, ifc = link[me].split(":")
            if node != dev:
                continue
            peer = link[other].split(":")[0]
            ifs.append((ifc, link, peer, link[f"{me}_ip"]))
    ifs.sort(key=lambda x: (x[0].startswith("ipsec"), [int(p) for p in re.findall(r"\d+", x[0])]))
    out = ["frr version 10.2", "frr defaults traditional", f"hostname {dev}", "log syslog informational",
           "service integrated-vtysh-config", "!", "interface lo", f" ip address {info['loopback']}/32",
           f" ip ospf area {D['ospf_area']}", " ip ospf passive", "!"]
    for ifc, link, peer, ip in ifs:
        pl = link["subnet"].split("/")[1]
        d = f"{peer.upper()}-IPSEC-T{link['tunnel']['if_id']}" if link.get("tunnel") else \
            desc(peer, link.get("carrier"), link.get("vlan"))
        out += [f"interface {ifc}", f" description {d}",
                f" ip address {ip}/{pl}", f" ip ospf area {D['ospf_area']}"]
        if link["protocol"] == "transport":      # yalnız IPsec taşıyan operatör hattı: OSPF yok
            out[-1:] = []
            out.append("!")
            continue
        if link["protocol"] == "ospf":
            out += [" ip ospf network point-to-point", f" ip ospf hello-interval {D['ospf_hello']}",
                    f" ip ospf dead-interval {D['ospf_dead']}", f" ip ospf cost {link.get('cost') or D['ospf_cost']}",
                    " ip ospf retransmit-interval 1"]   # kaybolan LSA güncellemesi 5 sn değil 1 sn sonra yeniden
        else:
            out.append(" ip ospf passive")
        out.append("!")
    out += ["router ospf", f" ospf router-id {info['loopback']}", " log-adjacency-changes detail",
            # hızlı yakınsama (FRR varsayılanı 5 sn'ye kadar): SPF 0/50/1000 ms, LSA üretimi 50 ms,
            # kabul 10 ms (RFC 2328: MinLSArrival < MinLSInterval)
            " timers throttle spf 0 50 1000", " timers throttle lsa all 50", " timers lsa min-arrival 10", "!"]
    open(f"{B}/configs/{dev}/frr.conf", "w").write("\n".join(out) + "\n")
    print(dev, len(ifs))
