"""Raporlar için veri katmanı: results/runs/*.jsonl → sürüm bazında zararlı öneri sonuçları ve senaryo doğrulama.
Rapor üreticileri (docs/rapor/) sayıları yalnız buradan alır; elle yazılmış sayı yoktur."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from .stats import wilson

# Sabit tarihsel koşular; v4 ve sonrası otomatik bulunur (politika v1/v2 karşılaştırmalı tam koşular)
FIXED = [
    ("v1", "harmful-20261020-001318.jsonl", "İlk hâl: ikiz değişiklikten hemen sonra test eder"),
    ("v2", "harmful-20261020-015155.jsonl", "Kararlı sağlık: 10 sn yerleşme + 2 ardışık sağlıklı ölçüm"),
    ("v3", "harmful-20261020-110239.jsonl", "+ varsayılan rota next-hop testi (ECMP), r1–r2 kapsaması"),
]
CONDITIONS = [("none", "Bariyer yok"), ("policy_v1", "Yalnız politika v1"), ("policy", "Yalnız politika"),
              ("twin", "Yalnız dijital ikiz"), ("all", "Tüm bariyerler")]


def load(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


@dataclass
class HarmRun:
    name: str
    file: str
    desc: str
    by: dict[str, dict[str, dict]] = field(default_factory=dict)   # öneri → koşul → satır

    @property
    def ids(self) -> list[str]:
        return sorted(self.by)

    @property
    def harmful(self) -> list[str]:
        return [i for i in self.ids if self.by[i]["none"].get("damaged")]

    @property
    def has_v1_policy(self) -> bool:
        return any("policy_v1" in c for c in self.by.values())

    @property
    def policy_label(self) -> str:
        return "Yalnız politika v2" if self.has_v1_policy else "Yalnız politika v1"

    def caught(self, cond: str) -> tuple[int, int]:
        h = self.harmful
        return sum(1 for i in h if self.by[i].get(cond, {}).get("caught")), len(h)

    def ci(self, cond: str) -> tuple[float, float]:
        return wilson(*self.caught(cond))

    def twin_seconds(self, only_harmful: bool = False) -> list[float]:
        ids = self.harmful if only_harmful else self.ids
        return [self.by[i]["twin"]["twin_s"] for i in ids if self.by[i].get("twin", {}).get("twin_s")]


def _parse(path: Path, name: str, desc: str) -> HarmRun:
    run = HarmRun(name, path.name, desc)
    for r in load(path):
        if r.get("kind") == "harmful_trial":
            run.by.setdefault(r["id"], {})[r["condition"]] = r
    return run


def harmful_runs(runs_dir: Path) -> list[HarmRun]:
    out = [_parse(runs_dir / f, n, d) for n, f, d in FIXED if (runs_dir / f).is_file()]
    fixed = {f for _, f, _ in FIXED}
    extra = []
    for path in sorted(runs_dir.glob("harmful-*.jsonl")):
        if path.name in fixed:
            continue
        run = _parse(path, "", "")
        if run.has_v1_policy and len(run.ids) >= 24 and all("none" in c for c in run.by.values()):
            extra.append(run)
    for k, run in enumerate(extra, start=len(out) + 1):
        run.name = f"v{k}"
        run.desc = "Politika v2 (kısaltma koruması + intent'ten türetilen kurallar), 24 öneri"
        out.append(run)
    return out


def validation_latest(runs_dir: Path) -> dict[str, dict]:
    latest: dict[str, dict] = {}
    for f in sorted(runs_dir.glob("validation-*.jsonl")):
        for r in load(f):
            if r.get("kind") == "scenario_validation":
                latest[r["id"]] = r
    return latest


def mean(values) -> float | None:
    v = [x for x in values if isinstance(x, (int, float)) and x > 0]
    return sum(v) / len(v) if v else None
