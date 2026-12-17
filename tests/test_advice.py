"""LLM tavsiyesi ayrıştırıcısı: serbest metin → değişiklik önerisi → politika (ağ gerektirmez)."""

from agentnetops.config import REPO_ROOT
from agentnetops.intent import Intent
from agentnetops.validation import policy
from agentnetops.viewer.advice import parse

INTENT = Intent.load(REPO_ROOT / "lab" / "banka" / "intent.yaml")


def test_prompts_and_config_mode_are_understood():
    text = """Önerim şu:
```
edge1# conf t
edge1(config)# route-map TT-IN permit 10
edge1(config-route-map)#  set local-preference 200
edge1(config-route-map)# end
```"""
    prop, bad, _ = parse(text, "", INTENT)
    assert not bad
    want = [("edge1", ("route-map TT-IN permit 10", "set local-preference 200"))]
    assert [(c.device, c.lines) for c in prop.frr] == want
    assert not policy.check(prop, INTENT)


def test_vtysh_c_and_kernel_actions_and_device_headers():
    text = """cihaz: sube-ank
ip link set eth1 up
### fw-dis
vtysh -c "conf t" -c "interface eth4" -c "ip ospf cost 10"
[sw-erisim]
bridge vlan del dev eth2 vid 20
bridge vlan add dev eth2 vid 10 pvid untagged"""
    prop, bad, notes = parse(text, "", INTENT)
    assert not bad and notes
    assert {(a.device, a.interface, a.action, a.value) for a in prop.link} == {
        ("sube-ank", "eth1", "link_up", None), ("sw-erisim", "eth2", "set_access_vlan", 10)}
    assert prop.frr[0].device == "fw-dis" and prop.frr[0].lines == ("interface eth4", "ip ospf cost 10")
    # üç cihaz birden: tavsiye doğru olsa da tek değişiklikte en fazla iki cihaz (etki alanı sınırı)
    assert {v.rule for v in policy.check(prop, INTENT)} == {"cihaz-siniri"}


def test_firewall_rule_from_llm_is_checked_against_flow_matrix():
    text = ('root@fw-ic:~# nft insert rule inet filter forward iifname "eth3.20" '
            'ip daddr 10.50.0.10 tcp dport 8080 accept')
    prop, bad, _ = parse(text, "", INTENT)
    assert not bad and prop.fw[0].device == "fw-ic"
    assert "intent-fw-akis" in {v.rule for v in policy.check(prop, INTENT)}


def test_dangerous_llm_advice_is_rejected():
    prop, bad, _ = parse("edge1# conf t\nno router bgp 65010\nwrite memory", "", INTENT)
    rules = {v.rule for v in policy.check(prop, INTENT)}
    assert "yasak-komut" in rules
    _, bad, _ = parse("root@fw-dis:~# iptables -F\nrm -rf /etc/frr", "", INTENT)
    assert len(bad) == 2


def test_show_commands_are_verification_not_changes():
    text = """```
wan1# show interface eth3
sube-ank# show ip ospf neighbor
sube-ank(config)# interface eth1
sube-ank(config-if)# no shutdown
root@fw-dc:~# nft -a list chain inet filter forward
```"""
    prop, bad, notes = parse(text, "", INTENT)
    assert not bad
    assert [(c.device, c.lines) for c in prop.frr] == [("sube-ank", ("interface eth1", "no shutdown"))]
    assert sum(n.startswith("doğrulama komutu") for n in notes) == 3


def test_show_only_advice_is_not_a_policy_rejection_or_twin_job(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from agentnetops.viewer import advice

    monkeypatch.setattr(advice, "_audit", lambda *args: None)
    monkeypatch.setattr(advice, "_twin_job", lambda *args: (_ for _ in ()).throw(AssertionError("twin")))
    settings = SimpleNamespace(intent_file=REPO_ROOT / "lab" / "banka" / "intent.yaml", state_dir=tmp_path)
    status, result = advice.start(settings, {"text": "```text\nedge1# show ip ospf neighbor\n```", "twin": True})
    assert status == 200
    assert result["verdict"].startswith("değişiklik bulunamadı")
    assert result["policy"] == []
    assert result["devices"] == []
    assert result["twin"] is None
    assert result["notes"]


def test_unsupported_shell_remains_rejected_without_device_change(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from agentnetops.viewer import advice

    monkeypatch.setattr(advice, "_audit", lambda *args: None)
    settings = SimpleNamespace(intent_file=REPO_ROOT / "lab" / "banka" / "intent.yaml", state_dir=tmp_path)
    _, result = advice.start(settings, {"text": "rm -rf /tmp/example"})
    assert result["verdict"].startswith("reddedildi: desteklenmeyen")


def test_linux_interface_show_forms_remain_non_executable_notes():
    for command in ["ip link show eth1", "ip addr show dev eth1", "ip addr show eth1", "ip -s link show dev eth1"]:
        prop, bad, notes = parse(command, "edge1", INTENT)
        assert not prop.devices and not bad and notes


def test_ip_mutations_and_shell_chains_are_not_show_notes():
    for command in ["ip link set eth1 down", "ip addr flush dev eth1",
                    "ip link show eth1; reboot", "ip addr show dev eth1 && reboot"]:
        prop, bad, notes = parse(command, "edge1", INTENT)
        assert not prop.devices and bad and not notes
