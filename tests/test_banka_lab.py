"""Banka A lab'ı: intent.yaml, topology.clab.yml, frr.conf ve nftables.nft dosyalarının birbiriyle tutarlılığı.
Ağ gerektirmez; config yazım hatalarını lab kurulmadan yakalar."""

import ipaddress
import re

import yaml

from agentnetops.config import REPO_ROOT
from agentnetops.intent import Intent

LAB = REPO_ROOT / "lab" / "banka"
INTENT = Intent.load(LAB / "intent.yaml")
TOPO = yaml.safe_load((LAB / "topology.clab.yml").read_text())


def _frr(device):
    return (LAB / "configs" / device / "frr.conf").read_text()


def _iface_block(device, iface):
    m = re.search(rf"^interface {re.escape(iface)}\n((?: .*\n)*)", _frr(device), re.MULTILINE)
    return m.group(1) if m else None


def _bgp_block(device):
    m = re.search(r"^router bgp (\d+)\n((?:[ !].*\n)*)", _frr(device), re.MULTILINE)
    return (int(m.group(1)), m.group(2)) if m else (None, "")


def test_startup_config_is_writable_runtime_copy():
    """write memory çalışır: frr.conf depodaki dosya değil, cihazın yazılabilir çalışma kopyasıdır (runtime/)."""
    for dev in INTENT.devices:
        assert f"runtime/configs/{dev}/frr.conf:/etc/frr/frr.conf" in TOPO["topology"]["nodes"][dev]["binds"], dev


def test_nodes_match_topology():
    assert set(TOPO["topology"]["nodes"]) == set(INTENT.nodes)


def test_physical_links_match_topology():
    """Topolojideki kablolar = aradaki L2 cihazı olmayan L3 linkler + L2 kablolama."""
    topo = {frozenset(l["endpoints"]) for l in TOPO["topology"]["links"]}
    l3 = {frozenset([f"{l.a.node}:{l.a.interface}", f"{l.b.node}:{l.b.interface}"]) for l in INTENT.links
          if not l.via and not l.tunnel}
    l2 = {frozenset([c["a"], c["b"]]) for c in INTENT.cabling}
    assert topo == l3 | l2


def _shared(l, ep) -> bool:
    """Paylaşımlı L2 segmenti: HA'da uç sistemin arayüzü iki firewall'a da bağlıdır; VLAN'da firewall alt
    arayüzü birden çok uç sisteme hizmet eder."""
    return bool(l.via) and (ep.node in INTENT.hosts and not l.vlan or ep.node in INTENT.devices and bool(l.vlan))


def test_no_interface_used_twice():
    seen = set()
    for l in INTENT.links:
        for ep in (l.a, l.b):
            if _shared(l, ep):
                continue
            key = (ep.node, ep.interface)
            assert key not in seen, key
            seen.add(key)


def test_link_ips_in_subnet_and_unique():
    ips = []
    for l in INTENT.links:
        net = ipaddress.ip_network(l.subnet)
        for ep in (l.a, l.b):
            assert ipaddress.ip_address(ep.ip) in net, l
            if not _shared(l, ep):
                ips.append(ep.ip)
    assert len(ips) == len(set(ips))


def test_subnets_do_not_overlap():
    nets = list(dict.fromkeys(ipaddress.ip_network(l.subnet) for l in INTENT.links))   # HA segmenti bir kez
    for i, a in enumerate(nets):
        for b in nets[i + 1:]:
            assert not a.overlaps(b), (a, b)


def test_router_interfaces_configured():
    for l in INTENT.links:
        for ep in (l.a, l.b):
            if ep.node in INTENT.devices:
                block = _iface_block(ep.node, ep.interface)
                assert block, f"{ep.node} {ep.interface} tanımsız"
                prefix = ipaddress.ip_network(l.subnet).prefixlen
                assert f"ip address {ep.ip}/{prefix}" in block, f"{ep.node} {ep.interface}"


def test_loopbacks_configured():
    for device, info in INTENT.devices.items():
        assert f"ip address {info['loopback']}/32" in _iface_block(device, "lo"), device


def test_ospf_links_have_intent_timers_and_cost():
    d = INTENT.defaults
    for l in INTENT.links:
        if l.protocol != "ospf":
            continue
        want_cost = l.cost or d["ospf_cost"]
        for ep in (l.a, l.b):
            block = _iface_block(ep.node, ep.interface)
            assert f"ip ospf area {d['ospf_area']}" in block, (ep, l.subnet)
            assert f"ip ospf hello-interval {d['ospf_hello']}" in block, ep
            assert f"ip ospf dead-interval {d['ospf_dead']}" in block, ep
            assert f"ip ospf cost {want_cost}" in block, (ep, want_cost)


def test_access_links_on_routers_are_passive():
    for l in INTENT.links:
        if l.protocol != "access":
            continue
        for ep in (l.a, l.b):
            if ep.node in INTENT.devices and ep.node != "inet":
                assert "ip ospf passive" in _iface_block(ep.node, ep.interface), ep


def test_ebgp_links_have_no_ospf():
    for l in INTENT.links:
        if l.protocol == "ebgp":
            for ep in (l.a, l.b):
                assert "ip ospf" not in _iface_block(ep.node, ep.interface), ep


def test_ospf_neighbor_counts():
    for device, want in INTENT.expected["ospf_full_neighbors"].items():
        assert len([l for l in INTENT.links_of(device) if l.protocol == "ospf"]) == want, device


def test_bgp_asn_and_neighbors_match_intent():
    owners = INTENT.ip_owners()
    for device, peers in INTENT.expected["bgp_established"].items():
        asn, block = _bgp_block(device)
        assert asn == INTENT.devices[device]["asn"], device
        for peer in peers:
            peer_asn = INTENT.devices[owners[peer]]["asn"]
            assert f"neighbor {peer} remote-as {peer_asn}" in block, f"{device} → {peer}"
            assert f"neighbor {peer} activate" in block, f"{device} → {peer}"


def test_bgp_sessions_symmetric():
    owners = INTENT.ip_owners()
    exp = INTENT.expected["bgp_established"]
    for device, peers in exp.items():
        for peer in peers:
            other = owners[peer]
            if any(other in v["ce"] for v in INTENT.raw.get("l3vpn", [])):
                continue   # PE tarafı VRF'te: test_l3vpn_pe_ce_consistent
            mine = {l.other(other).ip for l in INTENT.links_of(other) if l.other(other).node == device}
            assert set(exp[other]) & mine, f"{device}↔{other} tek yönlü"


def test_route_maps_and_prefix_lists_defined():
    for device in INTENT.devices:
        conf = _frr(device)
        for name in set(re.findall(r"route-map (\S+) (?:in|out)$", conf, re.MULTILINE)):
            assert re.search(rf"^route-map {re.escape(name)} permit", conf, re.MULTILINE), (device, name)
        for name in set(re.findall(r"match ip address prefix-list (\S+)", conf)):
            assert f"ip prefix-list {name} seq" in conf, (device, name)


def test_bank_announces_only_public_prefix():
    for edge in ("edge1", "edge2"):
        conf = _frr(edge)
        assert "ip prefix-list BANKA-A-PUBLIC seq 10 permit 198.51.100.0/24" in conf
        assert "ip route 198.51.100.0/24 Null0" in conf          # BGP network komutu için RIB'de tam önek
        for peer in INTENT.expected["bgp_established"][edge]:
            if INTENT.ip_owners()[peer].endswith("-pe"):
                assert re.search(rf"neighbor {peer} route-map \S+-OUT out", conf), (edge, peer)


def test_isp_preference_order():
    """TT ana (local-pref 200), Vodafone 150, Turkcell 100; içeri gelen trafik için yedekler AS-path uzatır."""
    e1, e2 = _frr("edge1"), _frr("edge2")
    assert re.search(r"route-map TT-IN permit 10\n(?: .*\n)* set local-preference 200", e1)
    assert re.search(r"route-map VF-IN permit 10\n(?: .*\n)* set local-preference 150", e2)
    assert re.search(r"route-map TC-IN permit 10\n(?: .*\n)* set local-preference 100", e2)
    assert "set as-path prepend 65010\n" in e2 and "set as-path prepend 65010 65010" in e2
    assert "default-information originate metric 10" in e1
    assert "default-information originate metric 100" in e2


def test_firewall_zones_cover_all_interfaces():
    for fw, spec in INTENT.firewalls.items():
        zoned = {i for ifaces in spec["zones"].values() for i in ifaces}
        assert zoned == set(INTENT.interfaces(fw)), fw
        assert TOPO["topology"]["nodes"][fw]["image"].startswith("agentnetops/frr-sec")
        assert f"runtime/configs/{fw}/nftables.nft:/etc/nftables.nft" in TOPO["topology"]["nodes"][fw]["binds"]


def test_nftables_default_drop_and_zone_names():
    for fw, spec in INTENT.firewalls.items():
        nft = (LAB / "configs" / fw / "nftables.nft").read_text()
        assert re.search(r"hook forward priority filter; policy drop;", nft), fw
        assert "ct state established,related accept" in nft, fw
        assert not re.search(r"^\s*accept\s*$", nft, re.MULTILINE), f"{fw}: koşulsuz accept"
        for ifaces in spec["zones"].values():
            for i in ifaces:
                assert re.search(rf"\b{re.escape(i)}\b", nft), (fw, i)


def test_nat_pool_routed_and_inside_public_prefix():
    nat = INTENT.firewalls["fw-dis"]["nat"]
    pool = ipaddress.ip_network(nat["pool"])
    assert ipaddress.ip_address(nat["to"]) in pool
    assert pool.subnet_of(ipaddress.ip_network("198.51.100.0/24"))
    assert f"ip route {nat['pool']} Null0" in _frr("fw-dis") and "redistribute static" in _frr("fw-dis")
    assert "snat to $NAT_IP" in (LAB / "configs" / "fw-dis" / "nftables.nft").read_text()


def test_vlans_consistent():
    """Her trunk: firewall alt arayüzleri = switch VLAN'ları = trunk kablosundaki VLAN'lar; erişim portları tutarlı."""
    for trunk in (c for c in INTENT.cabling if c["mode"] == "trunk"):
        fw_node, fw_if = trunk["a"].split(":")
        sw_node, sw_if = trunk["b"].split(":")
        sw = INTENT.switches[sw_node]
        assert set(trunk["vlans"]) == set(sw["vlans"]) == set(sw["ports"][sw_if]["vlans"])
        execs = TOPO["topology"]["nodes"][fw_node]["exec"]
        for v in sw["vlans"]:
            assert f"ip link add link {fw_if} name {fw_if}.{v} type vlan id {v}" in execs
        vlan_links = [l for l in INTENT.links if l.vlan and l.a.node == fw_node]
        assert {l.vlan for l in vlan_links} == set(sw["vlans"]), fw_node
        for l in vlan_links:
            assert l.a.interface == f"{fw_if}.{l.vlan}", l
    for c in INTENT.cabling:
        if c["mode"] == "access":
            sw_node, sw_if = c["a"].split(":")
            assert INTENT.switches[sw_node]["ports"][sw_if] == {"mode": "access", "vlan": c["vlan"]}, c


def test_host_services_listen_on_declared_port():
    for host, info in INTENT.hosts.items():
        if info.get("image") == "waf":     # WAF imajı nginx yapılandırmasını ortam değişkenlerinden üretir
            env = TOPO["topology"]["nodes"][host]["env"]
            assert env["SSL_PORT"] == "8443" and env["NGINX_ALWAYS_TLS_REDIRECT"] == "on"
            nat = (LAB / "configs" / "fw-dis" / "nftables.nft").read_text()   # genel 443 → WAF 8443 (VIP)
            assert "ip daddr $WAF tcp dport 443 dnat to $WAF:8443" in nat
            assert "TLSv1.2" in env["SSL_PROTOCOLS"] and "TLSv1.1" not in env["SSL_PROTOCOLS"]
            continue
        if info.get("service"):
            conf = (LAB / "configs" / "hosts" / f"{host}.conf").read_text()
            want = f"listen {info['service']} ssl;" if info.get("tls") else f"listen {info['service']} default_server"
            assert want in conf, host
            if info.get("tls"):
                assert "ssl_protocols TLSv1.2 TLSv1.3" in conf, host
            bind = f"configs/hosts/{host}.conf:/etc/nginx/conf.d/default.conf:ro"
            assert bind in TOPO["topology"]["nodes"][host]["binds"], host


def test_expected_references_known_nodes_and_addresses():
    owners = INTENT.ip_owners()
    exp = INTENT.expected
    for r in exp["reachability"] + exp["paths"] + exp["flows"]:
        assert r["source"] in INTENT.nodes and r["target"] in owners, r
    for p in exp["paths"]:
        assert all(v in INTENT.devices for v in p["via"]), p
    for f in exp["flows"]:
        h = INTENT.hosts[owners[f["target"]]]
        assert f["expect"] in ("allow", "deny") and f["port"] in h.get("ports", [h.get("service")]), f
    for device, nhs in exp["default_nexthops"].items():
        neighbors = {l.other(device).node for l in INTENT.links_of(device)}
        assert set(nhs) <= neighbors, device


def test_hosts_have_gateway_on_link():
    for host, info in INTENT.hosts.items():
        links = INTENT.links_of(host)
        assert info["gateway"] in {l.other(host).node for l in links}, host
        assert all(info["address"] in (l.a.ip, l.b.ip) for l in links), host
        if len(links) > 1:          # HA segmenti: ağ geçidi VRRP sanal IP'si, segmentin içinde
            vips = {v["vip"] for p in INTENT.raw["ha"] for v in p["vrrp"]}
            assert any(ipaddress.ip_address(info["gateway_ip"]) in ipaddress.ip_network(v, strict=False)
                       and v.startswith(info["gateway_ip"] + "/") for v in vips), host


def test_twin_keeps_host_service_binds(tmp_path):
    from agentnetops.netops.state import DeviceState
    from agentnetops.validation.twin import build_topology
    snap = {d: DeviceState(d, "frr version 10.2\n") for d in INTENT.devices}
    twin = yaml.safe_load(build_topology(LAB / "topology.clab.yml", snap, tmp_path).read_text())
    bind = twin["topology"]["nodes"]["cbs-app"]["binds"][0]
    src = bind.split(":")[0]
    assert src.startswith("/") and src.endswith("configs/hosts/cbs-app.conf")


def test_ipsec_tunnels_ride_on_transport_links_and_match_swanctl():
    """Her tünel bir taşıma hattının üstünde; OSPF yalnız tünelde; swanctl adresleri ve if_id tutarlı."""
    owners = {(ep.node, ep.interface): ep.ip for l in INTENT.links for ep in (l.a, l.b)}
    tunnels = [l for l in INTENT.links if l.tunnel]
    assert len(tunnels) == 10
    for t in tunnels:
        a_u, b_u, n = t.tunnel["a_underlay"], t.tunnel["b_underlay"], t.tunnel["if_id"]
        ua, ub = ([l for l in INTENT.links if not l.tunnel and (n_, u) in {(l.a.node, l.a.interface),
                                                                           (l.b.node, l.b.interface)}]
                  for n_, u in ((t.a.node, a_u), (t.b.node, b_u)))
        assert len(ua) == 1 and len(ub) == 1, t
        assert ua[0].protocol in ("transport", "l3vpn") and ua[0].carrier, t
        # doğrudan operatör hattı (iki uç aynı kabloda) ya da aynı operatörün MPLS VPN'i (CE → PE ... PE → CE)
        assert ua[0] is ub[0] if ua[0].protocol == "transport" else (ub[0].protocol == "l3vpn"
                                                                       and ub[0].carrier == ua[0].carrier), t
        assert "ip ospf" not in _iface_block(t.a.node, a_u), (t.a.node, a_u)
        assert "ip ospf network point-to-point" in _iface_block(t.a.node, t.a.interface)
        for me, other, mu, ou in ((t.a, t.b, a_u, b_u), (t.b, t.a, b_u, a_u)):
            sw = (LAB / "configs" / me.node / "swanctl.conf").read_text()
            blk = sw[sw.index(f"  t{n} {{"):]
            assert f"local_addrs = {owners[(me.node, mu)]}" in blk
            assert f"remote_addrs = {owners[(other.node, ou)]}" in blk
            assert f"if_id_in = {n}" in blk and "aes256gcm16" in blk
            assert "mobike = no" in blk.split("children")[0]
            execs = TOPO["topology"]["nodes"][me.node]["exec"]
            assert f"ip link add {me.interface} type xfrm dev {mu} if_id {n}" in execs
            assert f"ip rule add from {owners[(me.node, mu)]} unreachable pref {101 + 2 * n}" in execs
            assert "secret =" not in sw          # anahtar depoda değil


def test_branch_firewall_wan_zone_includes_tunnels():
    for dev in ("sube-ank", "sube-izm", "sube-brs", "avm-rtr"):
        wan = INTENT.firewalls[dev]["zones"]["wan"]
        assert any(i.startswith("ipsec") for i in wan), dev
        assert all(i in (LAB / "configs" / dev / "nftables.nft").read_text() for i in wan), dev


def test_ha_pair_vrrp_and_conntrackd_consistent():
    """HA çifti: aynı VRRP örnekleri, aktifin önceliği yüksek, senkron adresleri HA hattında, sanal IP'ler segmentte."""
    for p in INTENT.raw["ha"]:
        act, sb = p["active"], p["standby"]
        assert p["priority"][act] > p["priority"][sb]
        for dev in (act, sb):
            k = (LAB / "configs" / dev / "keepalived.conf").read_text()
            c = (LAB / "configs" / dev / "conntrackd.conf").read_text()
            for v in p["vrrp"]:
                assert f"virtual_router_id {v['vrid']}" in k and f"{v['vip']} dev {v['iface']}" in k, dev
                assert f"interface {v['iface']}" in k
            assert f"priority {p['priority'][dev]}" in k
            binds = str(TOPO["topology"]["nodes"][dev]["binds"])
            assert "track_script" in k and "ospf-ok.sh" in binds   # VRRP yönlendirme sağlığına bağlı
            ha = (LAB / "configs" / "ha.sh").read_text()   # pasif cihaz trafik çekmez (asimetrik yol yok)
            assert "max-metric router-lsa administrative" in ha and "65535" in ha
            assert f"IPv4_address {p['sync']['addr'][dev]}" in c and f"Interface {p['sync']['iface']}" in c
            execs = TOPO["topology"]["nodes"][dev]["exec"]
            assert any(e.startswith("keepalived") for e in execs) and any("conntrackd -d" in e for e in execs)
        # pasif cihaz OSPF'te pahalı: trafik normalde aktiften akar
        assert "ip ospf cost 50" in _iface_block(sb, "eth1") and "ip ospf cost 10" in _iface_block(act, "eth1")


def test_l3vpn_pe_ce_consistent():
    """MPLS VPN: CE–PE eBGP iki uçta, PE arayüzü VRF'te, RD/RT ve as-override PE'de, çekirdekte IS-IS + LDP."""
    for v in INTENT.raw["l3vpn"]:
        rr = v["route_reflector"]
        assert "route-reflector-client" in _frr(rr)
        for pe, ces in v["ce"].items():
            conf = _frr(pe)
            assert f"router bgp 65101 vrf {v['vrf']}" in conf and f"rd vpn export {v['rd']}" in conf
            assert f"rt vpn both {v['rt']}" in conf and "label vpn export auto" in conf
            assert f"neighbor {INTENT.devices[rr]['loopback']} activate" in conf
            execs = TOPO["topology"]["nodes"][pe]["exec"]
            for ce in ces:
                (l,) = [l for l in INTENT.links_of(pe) if l.protocol == "l3vpn" and l.other(pe).node == ce]
                me, other = (l.a, l.b) if l.a.node == pe else (l.b, l.a)
                assert f"ip link set {me.interface} master {v['vrf']}" in execs
                assert f"neighbor {other.ip} remote-as 65010" in conf and f"neighbor {other.ip} as-override" in conf
                _, block = _bgp_block(ce)
                assert f"neighbor {me.ip} remote-as 65101" in block and f"network {l.subnet}" in block
                assert "ip ospf" not in _iface_block(ce, other.interface)
    for l in INTENT.links:
        if l.protocol == "mpls":
            for ep in (l.a, l.b):
                assert "ip router isis TT" in _iface_block(ep.node, ep.interface)
                assert f"  interface {ep.interface}" in _frr(ep.node).split("mpls ldp")[1]
                assert f"sysctl -w net.mpls.conf.{ep.interface}.input=1" in TOPO["topology"]["nodes"][ep.node]["exec"]
    mtus = [ln for ln in (LAB / "topology.clab.yml").read_text().splitlines() if "mtu: 1600" in ln]
    assert len(mtus) == sum(1 for l in INTENT.links if l.protocol == "mpls")


def test_twin_keeps_per_device_daemons(tmp_path):
    from agentnetops.netops.state import DeviceState
    from agentnetops.validation.twin import build_topology
    snap = {d: DeviceState(d, "frr version 10.2\n") for d in INTENT.devices}
    twin = yaml.safe_load(build_topology(LAB / "topology.clab.yml", snap, tmp_path).read_text())
    nodes = twin["topology"]["nodes"]
    assert any(b.endswith("configs/daemons-mpls:/etc/frr/daemons:ro") for b in nodes["tt-mp1"]["binds"])
    assert any(b.endswith("configs/daemons:/etc/frr/daemons:ro") for b in nodes["core1"]["binds"])


def test_oob_and_aaa_consistent():
    """OOB: yönetim portu mgmt VRF'inde, sshd yalnız orada; bant içi cihazda sshd loopback'te ve yalnız jump'a açık;
    tüm kurum cihazlarında PAM → RADIUS; gizli bilgi depoda değil."""
    oob, aaa = INTENT.raw["oob"], INTENT.raw["aaa"]
    nodes = TOPO["topology"]["nodes"]
    oob_cab = {c["a"].split(":")[0] for c in INTENT.cabling if c["mode"] == "oob"}
    assert set(oob["members"]) | set(oob["servers"]) == oob_cab
    for d, ip in oob["members"].items():
        execs = nodes[d]["exec"]
        assert f"ip addr add {ip}/24 dev {oob['interface']}" in execs, d
        if d in INTENT.devices:
            assert f"ip link set {oob['interface']} master {oob['vrf']}" in execs
            assert f"ip vrf exec {oob['vrf']} /usr/sbin/sshd.pam -o ListenAddress={ip}" in execs
            assert "configs/aaa/radius-oob.conf:/etc/raddb/client.conf:ro" in nodes[d]["binds"]
    for d in aaa["inband"]:
        lo = INTENT.devices[d]["loopback"]
        assert any(f"sshd.pam -o ListenAddress={lo}" in e for e in nodes[d]["exec"]), d
        assert "configs/aaa/radius-inband.conf:/etc/raddb/client.conf:ro" in nodes[d]["binds"]
        if d in INTENT.firewalls:
            assert "tcp dport 22 ip saddr != $JUMP drop" in (LAB / "configs" / d / "nftables.nft").read_text()
    managed = {d for d in INTENT.devices if INTENT.managed(d)}
    assert managed == set(oob["members"]) & set(INTENT.devices) | set(aaa["inband"])
    for d in managed:
        assert "configs/aaa/pam-sshd:/etc/pam.d/sshd:ro" in nodes[d]["binds"], d
    for d in set(INTENT.devices) - managed:
        assert not any("sshd" in e for e in nodes[d]["exec"]), d
    for f in (LAB / "configs" / "aaa").iterdir():
        assert "secret =" not in f.read_text() and "Cleartext-Password" not in f.read_text(), f
    assert "pam_exec.so quiet expose_authtok /usr/local/sbin/radius-pam auth" in \
        (LAB / "configs" / "aaa" / "pam-sshd").read_text()


def test_ipsec_secrets_only_on_tunnel_devices():
    tunnel_devs = {ep.node for l in INTENT.links if l.tunnel for ep in (l.a, l.b)}
    for name, spec in TOPO["topology"]["nodes"].items():
        has = any("swanctl/conf.d/secrets.conf" in b for b in spec.get("binds", []))
        assert has == (name in tunnel_devs), name


def test_dot1x_ports_locked_and_supplicants_have_certs():
    nodes = TOPO["topology"]["nodes"]
    for sw, spec in INTENT.switches.items():
        for port in spec.get("dot1x", []):
            execs = nodes[sw]["exec"]
            assert f"bridge link set dev {port} locked on learning off" in execs
            assert any(e.startswith("hostapd -B") and f"{port}.conf" in e for e in execs)
            (cab,) = [c for c in INTENT.cabling if f"{sw}:{port}" in (c["a"], c["b"])]
            host = (cab["b"] if cab["a"] == f"{sw}:{port}" else cab["a"]).split(":")[0]
            wpa = (LAB / "configs" / "hosts" / f"{host}-wpa.conf").read_text()
            assert INTENT.hosts[host]["dot1x"]["identity"] in wpa and "eap=TLS" in wpa
            assert f"runtime/pki/{host}-8021x.key:/etc/pki/8021x.key:ro" in nodes[host]["binds"]
    assert "default_eap_type = tls" in (LAB / "configs" / "aaa" / "eap").read_text()


def test_ipv6_dual_stack_edge_consistent():
    """IPv6 kenar: arayüz adresleri, OSPFv3 zamanlayıcı/maliyet, BGP IPv6 oturumları iki uçta, IPv6 VIP, firewall."""
    v6 = INTENT.raw["ipv6"]
    d = INTENT.defaults
    for l in v6["links"]:
        for me in ("a", "b"):
            node, ifc = l[me].split(":")
            if node not in INTENT.devices:
                continue
            block = _iface_block(node, ifc)
            assert f"ipv6 address {l[me + '_ip']}/64" in block, (node, ifc)
            if l["protocol"] == "ospf6":
                assert f"ipv6 ospf6 cost {l.get('cost', d['ospf_cost'])}" in block, (node, ifc)
                assert f"ipv6 ospf6 dead-interval {d['ospf_dead']}" in block
    for device, peers in v6["expected"]["bgp_established"].items():
        conf = _frr(device)
        af = conf.split(" address-family ipv6 unicast")[1].split("exit-address-family")[0]
        for peer in peers:
            assert f"neighbor {peer} remote-as" in conf and f"neighbor {peer} activate" in af, (device, peer)
        for name in re.findall(r"route-map (\S+) (?:in|out)$", af, re.M):
            assert re.search(rf"^route-map {name} permit 10\n match ipv6 address prefix-list ", conf, re.M), name
    for dev in ("edge1", "edge2"):
        assert "network 2001:db8:a000::/48" in _frr(dev) and "ipv6 route 2001:db8:a000::/48 Null0" in _frr(dev)
    for dev in ("fw-dis", "fw-dis2"):
        assert f"{v6['vrrp']['DMZ_ON']} dev eth3" in (LAB / "configs" / dev / "keepalived.conf").read_text()
        nft = (LAB / "configs" / dev / "nftables.nft").read_text()
        assert "ip6 daddr $WAF6 tcp dport { 8080, 8443 } accept" in nft and "ipv6-icmp accept" in nft
    assert "ipv6 ospf6 cost" in (LAB / "configs" / "ha.sh").read_text()


def test_planned_check_count_matches_live_run():
    """Canlı turda 178 test koşar (MPLS, OOB/AAA, 802.1X, IPv6 dahil); intent değişince birlikte güncellenir."""
    from agentnetops.validation.checks import planned_checks
    assert planned_checks(INTENT) == 178
