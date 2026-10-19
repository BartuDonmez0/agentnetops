import yaml

from agentnetops.config import REPO_ROOT
from agentnetops.netops.state import DeviceState
from agentnetops.validation.twin import TWIN_MGMT, build_topology


def test_twin_is_isolated_and_uses_snapshot(tmp_path):
    snap = {d: DeviceState(d, f"hostname {d}-SNAP\n") for d in ["r1", "r2", "r3", "r4", "r5", "r6"]}
    path = build_topology(REPO_ROOT / "lab" / "topology.clab.yml", snap, tmp_path)
    twin = yaml.safe_load(path.read_text())
    assert twin["name"] == "agentnetops-twin"
    assert twin["mgmt"] == TWIN_MGMT
    assert (tmp_path / "r1" / "frr.conf").read_text() == "hostname r1-SNAP\n"
    assert twin["topology"]["nodes"]["r1"]["binds"][0] == "r1/frr.conf:/etc/frr/frr.conf"
    # canlı topoloji değişmemiş olmalı
    live = yaml.safe_load((REPO_ROOT / "lab" / "topology.clab.yml").read_text())
    assert live["name"] == "agentnetops"


def test_clean_config_strips_header():
    from agentnetops.netops.state import clean_config
    raw = "Building configuration...\n\nCurrent configuration:\n!\nfrr version 10.2.1\nhostname r1\n"
    assert clean_config(raw) == "!\nfrr version 10.2.1\nhostname r1\n"
