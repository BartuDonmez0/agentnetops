"""İç OSPF yönlendiricilerinin frr.conf'unu intent.yaml'dan üretir (edge, operatör ve fw-dis elle yazılır)."""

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
    ifs.sort(key=lambda x: [int(p) for p in x[0].removeprefix("eth").split(".")])
    out = ["frr version 10.2", "frr defaults traditional", f"hostname {dev}", "log syslog informational",
           "service integrated-vtysh-config", "!", "interface lo", f" ip address {info['loopback']}/32",
           f" ip ospf area {D['ospf_area']}", " ip ospf passive", "!"]
    for ifc, link, peer, ip in ifs:
        pl = link["subnet"].split("/")[1]
        out += [f"interface {ifc}", f" description {desc(peer, link.get('carrier'), link.get('vlan'))}",
                f" ip address {ip}/{pl}", f" ip ospf area {D['ospf_area']}"]
        if link["protocol"] == "ospf":
            out += [" ip ospf network point-to-point", f" ip ospf hello-interval {D['ospf_hello']}",
                    f" ip ospf dead-interval {D['ospf_dead']}", f" ip ospf cost {link.get('cost') or D['ospf_cost']}"]
        else:
            out.append(" ip ospf passive")
        out.append("!")
    out += ["router ospf", f" ospf router-id {info['loopback']}", " log-adjacency-changes detail", "!"]
    open(f"{B}/configs/{dev}/frr.conf", "w").write("\n".join(out) + "\n")
    print(dev, len(ifs))
