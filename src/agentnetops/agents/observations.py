"""Yönetilen fiziksel bağlantılar için salt okunur ön teşhis kanıtı."""

from __future__ import annotations

import json
import re
import time
from concurrent.futures import ThreadPoolExecutor, wait

from ..intent import Intent
from ..netops import allowlist
from ..netops.runner import DockerRunner

# Fiziksel Ethernet; VLAN alt arayüzü ve tünel durumu ayrı incelenir.
_PHYSICAL_IFACE = re.compile(r"^eth[1-9][0-9]*$")
_GLOBAL_BUDGET_S = 15.0
_READ_TIMEOUT_S = 6.0
_MAX_WORKERS = 4


def _unknown(device: str | None, interface: str | None, code: str) -> dict:
    """Belirsiz kanıt üret; hata metni veya olası gizli veri ekleme."""
    return {"device": device, "interface": interface, "status": "unknown",
            "admin_up": None, "oper_state": None, "mtu": None, "error_code": code}


def _read_device(device: str, interfaces: list[str], runner: DockerRunner) -> dict[str, dict]:
    """Tek sabit argv çağrısıyla cihazın fiziksel arayüz durumunu oku."""
    expected = set(interfaces)
    results = {name: _unknown(device, name, "missing") for name in interfaces}
    try:
        output = runner.netns(device, ["ip", "-j", "link", "show"], timeout_s=_READ_TIMEOUT_S)
        rows = json.loads(output)
        if not isinstance(rows, list):
            return {name: _unknown(device, name, "invalid_output") for name in interfaces}
        by_name: dict[str, dict] = {}
        invalid_names: set[str] = set()
        for row in rows:
            if not isinstance(row, dict):
                continue
            name = row.get("ifname")
            if name not in expected:
                continue
            if name in by_name or name in invalid_names:
                by_name.pop(name, None)
                invalid_names.add(name)
                continue
            by_name[name] = row
        for name in interfaces:
            row = by_name.get(name)
            if row is None:
                code = "duplicate_interface" if name in invalid_names else "missing_interface"
                results[name] = _unknown(device, name, code)
                continue
            flags = row.get("flags")
            mtu = row.get("mtu")
            oper = row.get("operstate")
            if (not isinstance(flags, list) or not all(isinstance(flag, str) for flag in flags)
                    or isinstance(mtu, bool) or not isinstance(mtu, int) or mtu <= 0
                    or not isinstance(oper, str)):
                results[name] = _unknown(device, name, "invalid_interface_data")
                continue
            results[name] = {"device": device, "interface": name, "status": "observed",
                             "admin_up": "UP" in flags, "oper_state": oper.lower(), "mtu": mtu}
        return results
    except Exception:
        return {name: _unknown(device, name, "read_failed") for name in interfaces}


def collect_interface_observations(intent: Intent, runner: DockerRunner, *,
                                   deadline: float | None = None) -> list[dict]:
    """Oku yönetilen fiziksel arayüzleri sınırlı süre ve sabit argv ile."""
    try:
        devices = sorted(intent.devices)
    except Exception:
        return [_unknown(None, None, "intent_unavailable")]

    scoped: dict[str, list[str]] = {}
    for device in devices:
        try:
            if not intent.managed(device):
                continue
            names = {name for name in intent.interfaces(device)
                     if (isinstance(name, str) and _PHYSICAL_IFACE.fullmatch(name)
                         and name != getattr(intent, "management_interface", "eth0"))}
            for name in names:
                allowlist.render("interface_detail", {"interface": name})
            if names:
                scoped[device] = sorted(names)
        except Exception:
            scoped[device] = []

    if any(not names for names in scoped.values()):
        observations = [_unknown(device, None, "intent_unavailable")
                        for device, names in scoped.items() if not names]
        scoped = {device: names for device, names in scoped.items() if names}
    else:
        observations = []
    if not scoped:
        return observations

    deadline = deadline if deadline is not None else time.monotonic() + _GLOBAL_BUDGET_S
    if time.monotonic() >= deadline:
        return [*observations,
                *(_unknown(device, name, "global_timeout")
                  for device, names in scoped.items() for name in names)]
    pool = ThreadPoolExecutor(max_workers=min(_MAX_WORKERS, len(scoped)))
    futures = {pool.submit(_read_device, device, names, runner): device
               for device, names in scoped.items()}
    try:
        done, pending = wait(futures, timeout=max(0.0, deadline - time.monotonic()))
        for future in done:
            device = futures[future]
            try:
                observations.extend(future.result().values())
            except Exception:
                observations.extend(_unknown(device, name, "read_failed") for name in scoped[device])
        for future in pending:
            future.cancel()
            device = futures[future]
            observations.extend(_unknown(device, name, "global_timeout") for name in scoped[device])
    finally:
        # Çalışan çağrıları birleştir; her alt süreçte kesin okuma zaman aşımı var.
        pool.shutdown(wait=True, cancel_futures=True)
    return sorted(observations, key=lambda row: (row["device"] or "", row["interface"] or ""))


def _valid_cost(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _unknown_cost(device: str, interface: str, expected: int | None, code: str) -> dict:
    return {"kind": "ospf_cost", "device": device, "interface": interface,
            "status": "unknown", "expected_cost": expected, "observed_cost": None,
            "cost_matches": None, "error_code": code}


def _read_ospf_device(device: str, expected: dict[str, tuple[int | None, str]],
                      runner: DockerRunner) -> list[dict]:
    """Tek sabit vtysh sorgusuyla yalnız intent'te tanımlı OSPF arayüzlerini oku."""
    try:
        output = runner.vtysh(device, "show ip ospf interface json", timeout_s=_READ_TIMEOUT_S)
        payload = json.loads(output)
        rows = payload.get("interfaces") if isinstance(payload, dict) else None
        if not isinstance(rows, dict):
            return [_unknown_cost(device, iface, cost, "invalid_output")
                    for iface, (cost, _) in expected.items()]
    except Exception:
        return [_unknown_cost(device, iface, cost, "read_failed")
                for iface, (cost, _) in expected.items()]

    observations = []
    for interface, (expected_cost, expected_state) in expected.items():
        row = rows.get(interface)
        if not isinstance(row, dict):
            observations.append(_unknown_cost(device, interface, expected_cost, "missing_interface"))
            continue
        observed_cost = row.get("cost")
        if row.get("ospfEnabled") is not True or not _valid_cost(observed_cost):
            observations.append(_unknown_cost(device, interface, expected_cost, "invalid_or_disabled"))
            continue
        matches = observed_cost == expected_cost if expected_state == "valid" else None
        status = "observed" if matches is not None else "unknown"
        observations.append({"kind": "ospf_cost", "device": device, "interface": interface,
                             "status": status, "expected_cost": expected_cost,
                             "observed_cost": observed_cost, "cost_matches": matches,
                             **({"error_code": "intent_cost_unknown"} if matches is None else {})})
    return observations


def _expected_ospf_costs(intent: Intent) -> dict[str, dict[str, tuple[int | None, str]]]:
    """Intent'teki OSPF link maliyetlerini yönetilen cihaz ve arayüze göre grupla."""
    gathered: dict[str, dict[str, list[int]]] = {}
    for link in intent.links:
        if link.protocol != "ospf":
            continue
        cost = link.cost if link.cost is not None else intent.defaults.get("ospf_cost")
        for endpoint in (link.a, link.b):
            device, interface = endpoint.node, endpoint.interface
            if not intent.managed(device) or not isinstance(interface, str):
                continue
            if (interface == intent.management_interface or interface == "eth0"
                    or interface.startswith("eth0.")):
                continue
            try:
                allowlist.render("interface_detail", {"interface": interface})
            except Exception:
                continue
            gathered.setdefault(device, {}).setdefault(interface, []).append(cost)

    result = {}
    for device, interfaces in gathered.items():
        result[device] = {}
        for interface, costs in interfaces.items():
            if all(_valid_cost(cost) for cost in costs):
                unique = set(costs)
                if len(unique) == 1:
                    result[device][interface] = (next(iter(unique)), "valid")
                    continue
            result[device][interface] = (None, "unknown")
    return result


def collect_ospf_cost_observations(intent: Intent, runner: DockerRunner, *,
                                   deadline: float | None = None) -> list[dict]:
    """Karşılaştırma için OSPF maliyetlerini sınırlı ve salt okunur biçimde oku."""
    try:
        expected = _expected_ospf_costs(intent)
    except Exception:
        return [_unknown_cost("unknown", "unknown", None, "intent_unavailable")]
    if not expected:
        return []

    deadline = deadline if deadline is not None else time.monotonic() + _GLOBAL_BUDGET_S
    if time.monotonic() >= deadline:
        return [_unknown_cost(device, interface, cost, "global_timeout")
                for device, interfaces in expected.items()
                for interface, (cost, _) in interfaces.items()]
    pool = ThreadPoolExecutor(max_workers=min(_MAX_WORKERS, len(expected)))
    futures = {pool.submit(_read_ospf_device, device, interfaces, runner): device
               for device, interfaces in expected.items()}
    observations = []
    try:
        done, pending = wait(futures, timeout=max(0.0, deadline - time.monotonic()))
        for future in done:
            device = futures[future]
            try:
                observations.extend(future.result())
            except Exception:
                observations.extend(_unknown_cost(device, iface, cost, "read_failed")
                                    for iface, (cost, _) in expected[device].items())
        for future in pending:
            future.cancel()
            device = futures[future]
            observations.extend(_unknown_cost(device, iface, cost, "global_timeout")
                                for iface, (cost, _) in expected[device].items())
    finally:
        # Çalışan çağrıları birleştir; her alt süreçte kesin okuma zaman aşımı var.
        pool.shutdown(wait=True, cancel_futures=True)
    return sorted(observations, key=lambda row: (row["device"], row["interface"]))


def collect_diagnosis_observations(intent: Intent, runner: DockerRunner) -> list[dict]:
    """Fiziksel arayüz ve OSPF maliyet kanıtlarını birlikte döndür."""
    deadline = time.monotonic() + _GLOBAL_BUDGET_S
    return [*collect_interface_observations(intent, runner, deadline=deadline),
            *collect_ospf_cost_observations(intent, runner, deadline=deadline)]
