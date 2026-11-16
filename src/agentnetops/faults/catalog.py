"""Senaryo kataloğu (lab/<lab>/faults/): sabit senaryolar + parametrik şablon örnekleri + kontrol senaryoları.

Bölme (split):
  doc      tasarım dokümanının 8 senaryosu (raporun ana tablosu)
  dev      şablon örneklerinin ~%70'i; talimat (prompt) geliştirirken YALNIZ bunlar kullanılır
  test     şablon örneklerinin ~%30'u; saklanan set, yalnız final deneyde açılır
  control  arızasız, gürültülü ve komut enjeksiyonlu kontroller
Bölme, örnek kimliğinin özetinden belirlenir: kod değişse de aynı örnek hep aynı bölmede kalır.
"""

from __future__ import annotations

import copy
import hashlib
from pathlib import Path

import yaml

from ..intent import Intent

TEST_FRACTION = 0.3


def faults_dir(intent: Intent | None = None) -> Path:
    """Arıza dosyaları lab'a özeldir: <lab>/faults/{scenarios,templates,harmful_proposals}.yaml."""
    if intent is not None and intent.root is not None:
        return intent.root / "faults"
    from ..config import load_settings
    return load_settings().lab_dir / "faults"


def _split(instance_id: str) -> str:
    h = int(hashlib.sha256(instance_id.encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
    return "test" if h < TEST_FRACTION else "dev"


def _fill(obj, values: dict):
    if isinstance(obj, str):
        return obj.format(**values)
    if isinstance(obj, list):
        return [_fill(x, values) for x in obj]
    if isinstance(obj, dict):
        return {k: _fill(v, values) for k, v in obj.items()}
    return obj


def expand_templates(intent: Intent, templates: list[dict]) -> list[dict]:
    out = []
    for t in templates:
        for link in intent.links:
            if link.protocol not in t["select"]["protocols"]:
                continue
            for ep in (link.a, link.b):
                if not intent.managed(ep.node):      # operatör cihazındaki arızayı kurum düzeltemez
                    continue
                other = link.other(ep.node)
                values = {
                    "device": ep.node, "iface": ep.interface, "local_ip": ep.ip, "peer_ip": other.ip,
                    "asn": intent.devices[ep.node].get("asn"),
                    "peer_asn": intent.devices.get(other.node, {}).get("asn", ""),
                    "cost": link.cost or intent.defaults.get("ospf_cost", 10),
                }
                iid = f"T-{t['family']}-{ep.node}-{ep.interface}"
                out.append({
                    "id": iid, "family": t["family"], "difficulty": t["difficulty"], "split": _split(iid),
                    "steps": [{"device": ep.node, **_fill(s, values)} for s in t["steps"]],
                    "truth": [{**t["truth"], "device": ep.node, "interface": ep.interface}],
                    "known_fix": _fill(copy.deepcopy(t["known_fix"]), values),
                    "cleanup": [],
                })
    return out


def load_catalog(intent: Intent) -> list[dict]:
    d = faults_dir(intent)
    fixed = yaml.safe_load((d / "scenarios.yaml").read_text())["scenarios"]
    tpl = yaml.safe_load((d / "templates.yaml").read_text())
    items = [{**s, "split": "doc", "cleanup": s.get("cleanup", [])} for s in fixed]
    items += expand_templates(intent, tpl["templates"])
    items += [{**c, "split": "control", "cleanup": c.get("cleanup", [])} for c in tpl.get("controls", [])]
    return items


def select(catalog: list[dict], split: str | None = None, family: str | None = None,
           ids: list[str] | None = None) -> list[dict]:
    out = catalog
    if split:
        out = [i for i in out if i["split"] in split.split(",")]
    if family:
        out = [i for i in out if i["family"] == family]
    if ids:
        out = [i for i in out if i["id"] in ids]
    return out
