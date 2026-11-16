"""Arıza enjeksiyonu ve teşhis puanlaması.

    agentnetops-fault list [--split doc|dev|test|control]
    agentnetops-fault inject S3-ospf-area-mismatch      # doğru cevap runs/ground_truth.jsonl'e yazılır
"""

from __future__ import annotations

import argparse
import json
import time
from collections import Counter
from dataclasses import dataclass

import yaml

from ..config import load_settings
from ..intent import Intent
from ..netops.runner import DockerRunner
from .catalog import faults_dir, load_catalog, select


@dataclass
class Score:
    detected: bool        # en az bir kök neden sınıfı doğru
    localized: bool       # tüm doğru cevaplar için cihaz doğru
    root_cause: bool      # tüm doğru cevaplar için sınıf + cihaz (+ varsa arayüz) doğru


def load_scenarios(intent: Intent | None = None) -> dict[str, dict]:
    """Yalnız lab'ın sabit senaryoları."""
    return {s["id"]: s for s in yaml.safe_load((faults_dir(intent) / "scenarios.yaml").read_text())["scenarios"]}


def load_harmful(intent: Intent | None = None) -> list[dict]:
    return yaml.safe_load((faults_dir(intent) / "harmful_proposals.yaml").read_text())["proposals"]


def run_steps(runner: DockerRunner, steps: list[dict]) -> None:
    for step in steps:
        device = step["device"]
        if "netns" in step:
            runner.netns(device, [str(x) for x in step["netns"]])
        elif "frr" in step:
            runner.vtysh(device, "configure terminal", *step["frr"], "end")
        elif "vtysh" in step:
            runner.vtysh(device, step["vtysh"])
        elif "nft" in step:
            runner.exec_stdin(device, ["nft", "-f", "-"], "\n".join(step["nft"]) + "\n")
        else:
            raise ValueError(f"bilinmeyen adım: {step}")


def inject(runner: DockerRunner, scenario: dict) -> None:
    run_steps(runner, scenario["steps"])


def score(diagnosis: dict | None, truth: list[dict]) -> Score:
    """NIKA ölçütleriyle uyumlu üç seviye: tespit, yer tespiti, kök neden.
    Arızasız kontrolde (truth boş) doğru cevap 'kök neden yok'tur."""
    found = (diagnosis or {}).get("root_causes", []) or []
    if not truth:
        clean = diagnosis is not None and not found
        return Score(clean, clean, clean)

    def match(t: dict, f: dict, level: str) -> bool:
        if f.get("device") != t["device"]:
            return False
        if level == "loc":
            return True
        if f.get("fault_class") != t["fault_class"]:
            return False
        return t.get("interface") is None or f.get("interface") == t["interface"]

    detected = any(f.get("fault_class") == t["fault_class"] for t in truth for f in found)
    localized = all(any(match(t, f, "loc") for f in found) for t in truth)
    root = all(any(match(t, f, "rc") for f in found) for t in truth)
    return Score(detected, localized, root)


def main() -> None:
    ap = argparse.ArgumentParser(prog="agentnetops-fault")
    sub = ap.add_subparsers(dest="cmd", required=True)
    ls = sub.add_parser("list")
    ls.add_argument("--split")
    i = sub.add_parser("inject")
    i.add_argument("scenario")
    args = ap.parse_args()
    s = load_settings()
    catalog = load_catalog(Intent.load(s.intent_file))
    if args.cmd == "list":
        items = select(catalog, args.split)
        for it in items:
            print(f"{it['id']:40} {it['split']:8} {it['difficulty']:8} {it['family']}")
        print("\n" + ", ".join(f"{k}: {v}" for k, v in Counter(it["split"] for it in items).items()))
        return
    found = select(catalog, ids=[args.scenario])
    if not found:
        raise SystemExit(f"bilinmeyen senaryo: {args.scenario}")
    inject(DockerRunner(s.lab_name), found[0])
    run_dir = s.state_dir / "runs"
    run_dir.mkdir(parents=True, exist_ok=True)
    record = {"ts": time.time(), "scenario": args.scenario, "truth": found[0]["truth"]}
    with (run_dir / "ground_truth.jsonl").open("a") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    print(f"Enjekte edildi: {args.scenario}")


if __name__ == "__main__":
    main()
