"""İç OSPF yönlendiricilerinin ve operatör MPLS omurgasının frr.conf'unu intent.yaml'dan üretir
(edge, internet operatörleri ve çevre firewall'ları elle yazılır)."""

import ipaddress
import re
import sys
from pathlib import Path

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
        kind = ("MPLS-VPN" if "MPLS" in carrier
                else "METRO" if "Metro" in carrier else "4G-YEDEK" if "4G yedek" in carrier else "4G" if "4G" in carrier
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
            if all(i[0] != ifc for i in ifs):   # paylaşımlı segment (bir VLAN'da birden çok uç sistem): tek blok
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
        if link["protocol"] in ("transport", "l3vpn"):   # yalnız IPsec taşıyan operatör hattı: OSPF yok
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
    ce = [(link, ip, peer) for ifc, link, peer, ip in ifs if link["protocol"] == "l3vpn"]
    if ce:   # MPLS VPN CE'si: PE'ye yalnız kendi taşıma önekini duyurur, yalnız diğer CE taşıma öneklerini alır
        vpn = next(v for v in it["l3vpn"] if any(dev in c for c in v["ce"].values()))
        out += [f"router bgp {info['asn']}", f" bgp router-id {info['loopback']}", " bgp log-neighbor-changes",
                " no bgp default ipv4-unicast"]
        for link, _, peer in ce:
            pe_ip = link["b_ip"] if link["a"].startswith(dev + ":") else link["a_ip"]
            out += [f" neighbor {pe_ip} remote-as {it['devices'][peer]['asn']}",
                    f" neighbor {pe_ip} description {SHORT[vpn['operator']]}-MPLS-VPN-{peer.upper()}"]
        out += [" !", " address-family ipv4 unicast"]
        for link, _, _ in ce:
            pe_ip = link["b_ip"] if link["a"].startswith(dev + ":") else link["a_ip"]
            out += [f"  network {link['subnet']}", f"  neighbor {pe_ip} activate",
                    f"  neighbor {pe_ip} route-map {SHORT[vpn['operator']]}-VPN-IN in",
                    f"  neighbor {pe_ip} route-map {SHORT[vpn['operator']]}-VPN-OUT out"]
        op = SHORT[vpn["operator"]]
        out += [" exit-address-family", "!",
                f"ip prefix-list {op}-VPN-CE seq 5 permit {vpn['transport']} ge 30 le 30",
                *[f"ip prefix-list {op}-VPN-OWN seq {5 * (i + 1)} permit {link['subnet']}"
                  for i, (link, _, _) in enumerate(ce)], "!",
                f"route-map {op}-VPN-IN permit 10", f" match ip address prefix-list {op}-VPN-CE", "exit", "!",
                f"route-map {op}-VPN-OUT permit 10", f" match ip address prefix-list {op}-VPN-OWN", "exit", "!"]
    open(f"{B}/configs/{dev}/frr.conf", "w").write("\n".join(out) + "\n")
    print(dev, len(ifs))


def isis_net(lo: str) -> str:
    """IS-IS NET: alan 49.0001, sistem kimliği loopback'ten (100.70.255.1 → 1000.7025.5001)."""
    d = "".join(f"{int(o):03d}" for o in lo.split("."))
    return f"49.0001.{d[0:4]}.{d[4:8]}.{d[8:12]}.00"


# Operatör MPLS IP-VPN (RFC 4364): IS-IS L2 + LDP çekirdek, PE'de müşteri VRF'i, VPNv4 route reflector üzerinden
for vpn in it.get("l3vpn", []):
    dv = it["devices"]
    rr, vrf = vpn["route_reflector"], vpn["vrf"]
    asn = dv[rr]["asn"]
    mpls_nodes = [d for d, i in dv.items() if i.get("role", "").startswith("isp-mpls") and i.get("asn") == asn]
    for dev in mpls_nodes:
        lo = dv[dev]["loopback"]
        core, cust = [], []
        for link in it["links"]:
            for me, other in (("a", "b"), ("b", "a")):
                node, ifc = link[me].split(":")
                if node == dev:
                    (core if link["protocol"] == "mpls" else cust).append(
                        (ifc, link, link[other].split(":")[0], link[f"{me}_ip"], link[f"{other}_ip"]))
        core.sort(key=lambda x: int(x[0][3:]))
        cust.sort(key=lambda x: int(x[0][3:]))
        out = ["frr version 10.2", "frr defaults traditional", f"hostname {dev}", "log syslog informational",
               "service integrated-vtysh-config", "!"]
        if cust:
            out += [f"vrf {vrf}", "exit-vrf", "!"]
        out += ["interface lo", f" ip address {lo}/32", " ip router isis TT", " isis passive", "!"]
        for ifc, link, peer, ip, _ in core:
            out += [f"interface {ifc}", f" description CORE-{peer.upper()}",
                    f" ip address {ip}/{link['subnet'].split('/')[1]}", " ip router isis TT",
                    " isis network point-to-point", "!"]
        for ifc, link, peer, ip, _ in cust:
            out += [f"interface {ifc}", f" description CUST-{vrf}-{peer.upper()}",
                    f" ip address {ip}/{link['subnet'].split('/')[1]}", "!"]
        out += ["router isis TT", f" net {isis_net(lo)}", " is-type level-2-only", " metric-style wide",
                " log-adjacency-changes", "exit", "!",
                "mpls ldp", f" router-id {lo}", " !", " address-family ipv4", f"  discovery transport-address {lo}"]
        for ifc, *_ in core:
            out += ["  !", f"  interface {ifc}", "  exit"]
        out += ["  !", " exit-address-family", " !", "exit", "!"]
        pes = list(vpn["ce"])
        out += [f"router bgp {asn}", f" bgp router-id {lo}", " bgp log-neighbor-changes",
                " no bgp default ipv4-unicast"]
        if dev == rr:
            out += [" neighbor PE peer-group", f" neighbor PE remote-as {asn}", " neighbor PE update-source lo"]
            for pe in pes:
                out += [f" neighbor {dv[pe]['loopback']} peer-group PE",
                        f" neighbor {dv[pe]['loopback']} description {pe.upper()}"]
            out += [" !", " address-family ipv4 vpn", "  neighbor PE activate", "  neighbor PE route-reflector-client",
                    " exit-address-family", "!"]
        else:
            rlo = dv[rr]["loopback"]
            out += [f" neighbor {rlo} remote-as {asn}", f" neighbor {rlo} description {rr.upper()}-RR",
                    f" neighbor {rlo} update-source lo", " !", " address-family ipv4 vpn",
                    f"  neighbor {rlo} activate", " exit-address-family", "!"]
        if cust:
            out += [f"router bgp {asn} vrf {vrf}", f" bgp router-id {lo}", " bgp log-neighbor-changes"]
            for _, _, peer, _, ce_ip in cust:
                out += [f" neighbor {ce_ip} remote-as {dv[peer]['asn']}",
                        f" neighbor {ce_ip} description {vrf}-{peer.upper()}"]
            out += [" !", " address-family ipv4 unicast"]
            for *_, ce_ip in cust:   # tüm CE'ler aynı AS'te (65010): as-override
                out += [f"  neighbor {ce_ip} as-override", f"  neighbor {ce_ip} route-map {vrf}-CE-IN in",
                        f"  neighbor {ce_ip} route-map {vrf}-CE-OUT out"]
            out += ["  label vpn export auto", f"  rd vpn export {vpn['rd']}", f"  rt vpn both {vpn['rt']}",
                    "  export vpn", "  import vpn", " exit-address-family", "!",
                    f"ip prefix-list {vrf}-PE-CE seq 5 permit {vpn['transport']} ge 30 le 30", "!",
                    f"route-map {vrf}-CE-IN permit 10", f" match ip address prefix-list {vrf}-PE-CE", "exit", "!",
                    f"route-map {vrf}-CE-OUT permit 10", f" match ip address prefix-list {vrf}-PE-CE", "exit", "!"]
        ipaddress.ip_network(vpn["transport"])
        Path(f"{B}/configs/{dev}").mkdir(parents=True, exist_ok=True)
        Path(f"{B}/configs/{dev}/frr.conf").write_text("\n".join(out) + "\n")
        print(dev, len(core), len(cust))
