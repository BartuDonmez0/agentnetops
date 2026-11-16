import yaml

from agentnetops.config import REPO_ROOT
from agentnetops.intent import Intent
from agentnetops.netops.state import DeviceState
from agentnetops.validation.twin import TWIN_MGMT, build_topology

LAB = REPO_ROOT / "lab" / "banka"
INTENT = Intent.load(LAB / "intent.yaml")


def test_twin_is_isolated_and_uses_snapshot(tmp_path):
    snap = {d: DeviceState(d, f"hostname {d}-SNAP\n") for d in INTENT.devices}
    path = build_topology(LAB / "topology.clab.yml", snap, tmp_path)
    twin = yaml.safe_load(path.read_text())
    assert twin["name"] == "banka-twin"
    assert twin["mgmt"] == TWIN_MGMT
    assert (tmp_path / "core1" / "frr.conf").read_text() == "hostname core1-SNAP\n"
    assert twin["topology"]["nodes"]["core1"]["binds"][0] == "core1/frr.conf:/etc/frr/frr.conf"
    # canlı topoloji değişmemiş olmalı
    live = yaml.safe_load((LAB / "topology.clab.yml").read_text())
    assert live["name"] == "banka"


def test_clean_config_strips_header():
    from agentnetops.netops.state import clean_config
    raw = "Building configuration...\n\nCurrent configuration:\n!\nfrr version 10.2.1\nhostname core1\n"
    assert clean_config(raw) == "!\nfrr version 10.2.1\nhostname core1\n"
