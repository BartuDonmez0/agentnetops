"""Anlık görüntü yalnız bizim firewall tablomuzu yakalar (Docker'ın DNS kuralları geri yüklenemez)."""

from agentnetops.netops.state import capture_firewall


class FakeRunner:
    def __init__(self, has_filter: bool):
        self.has_filter = has_filter

    def exec_rc(self, device, argv):
        if argv[:5] == ["nft", "list", "table", "inet", "filter"]:
            return (0, "table inet filter {}", "") if self.has_filter else (1, "", "No such file or directory")
        return 0, "table ip nat { xt target DNAT }", ""


def test_non_firewall_device_has_no_firewall_snapshot():
    assert capture_firewall(FakeRunner(False), "core1") == ""


def test_firewall_device_snapshot_is_full_ruleset():
    assert "xt target" in capture_firewall(FakeRunner(True), "fw-dis")
