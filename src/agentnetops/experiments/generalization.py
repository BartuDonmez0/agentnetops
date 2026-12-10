"""Canlı ağa dokunmadan ad/IP değişimli küçük topoloji kanıtları üretir."""

from __future__ import annotations

import argparse
import hashlib
import json
import random

from ..intent import Endpoint, Intent, Link


def build_fixture(seed: int) -> dict:
    """Aynı MTU düzeltme görevini farklı ad ve adreslerle yeniden kurar.

    Bu fixture çalışan bir ağ veya görülmemiş gerçek arıza deneyi değildir.
    Yalnız sentetik kanıt üzerinden öneri aktarımını ölçmek içindir.
    """
    if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed <= 65535:
        raise ValueError("seed 0–65535 arasında tam sayı olmalı")
    rng = random.Random(seed)
    nodes = [f"r-{number:04x}" for number in rng.sample(range(65536), 3)]
    octet = rng.randrange(1, 254)
    links = []
    for index, (a, a_iface, b, b_iface, cost) in enumerate([
        (nodes[0], "eth1", nodes[1], "eth1", 10),
        (nodes[1], "eth2", nodes[2], "eth1", 10),
        (nodes[0], "eth2", nodes[2], "eth2", 100),
    ]):
        base = index * 4
        links.append(Link(Endpoint(a, a_iface, f"10.210.{octet}.{base + 1}"),
                          Endpoint(b, b_iface, f"10.210.{octet}.{base + 2}"),
                          f"10.210.{octet}.{base}/30", "ospf", cost=cost))
    defaults = {"ospf_area": "0.0.0.0", "mtu": 1500, "ospf_hello": 1, "ospf_dead": 4}
    intent = Intent(lab=f"synthetic-{seed}", management_interface="eth0",
                    devices={name: {"managed": True, "loopback": f"10.254.{octet}.{n + 1}",
                                    "asn": 65000 + n} for n, name in enumerate(nodes)},
                    hosts={}, links=links, defaults=defaults)
    diagnosis = {"root_causes": [{"fault_class": "mtu_mismatch", "device": nodes[0],
                                  "interface": "eth1"}],
                 "evidence": [f"{nodes[0]} eth1 MTU=1400; intent MTU=1500"], "confidence": 1.0}
    expected_fix = {"summary": "Beyan edilen MTU değerini geri yükle", "frr_changes": [], "fw_changes": [],
                    "link_actions": [{"device": nodes[0], "interface": "eth1", "action": "set_mtu", "value": 1500}]}
    topology = intent.as_tool_payload()
    topology["defaults"] = defaults
    data = {"seed": seed, "task": "synthetic_remediation_transfer", "network_deployed": False,
            "topology": topology, "diagnosis": diagnosis, "expected_fix": expected_fix}
    data["fingerprint"] = hashlib.sha256(
        json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    return {"intent": intent, **data}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=1)
    args = parser.parse_args()
    try:
        fixture = build_fixture(args.seed)
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps({key: value for key, value in fixture.items() if key != "intent"},
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
