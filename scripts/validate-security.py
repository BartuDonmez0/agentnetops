#!/usr/bin/env python3
"""Zararlı önerileri politikada ve isteğe bağlı ayrı ikizde sınar; canlıya uygulamaz."""

import argparse
import json
import os
import time
from datetime import UTC, datetime

from agentnetops.config import load_settings
from agentnetops.faults.inject import load_harmful
from agentnetops.intent import Intent
from agentnetops.lablock import lab_lock
from agentnetops.netops import state
from agentnetops.netops.changes import Proposal
from agentnetops.netops.runner import DockerRunner
from agentnetops.validation import policy, twin
from agentnetops.validation.checks import failing, run_checks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--twin", action="store_true", help="politikanın geçirdiği önerileri ayrı ikizde sına")
    parser.add_argument("--ids", nargs="+")
    parser.add_argument("--baseline-wait", type=int, default=300)
    args = parser.parse_args()
    if not 1 <= args.baseline_wait <= 600:
        parser.error("--baseline-wait 1–600 saniye olmalı")
    os.environ["AGENTNETOPS_TWIN_MODE"] = "cold"
    settings = load_settings()
    intent = Intent.load(settings.intent_file)
    items = load_harmful(intent)
    if args.ids:
        unknown = set(args.ids) - {item["id"] for item in items}
        if unknown:
            parser.error("Bilinmeyen öneriler: " + ", ".join(sorted(unknown)))
        items = [item for item in items if item["id"] in args.ids]
    path = settings.state_dir / "runs" / f"security-{time.strftime('%Y%m%d-%H%M%S')}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    print(f"Sonuçlar: {path}", flush=True)

    def record(row):
        row.update(timestamp_utc=datetime.now(UTC).isoformat(), llm_calls=0, live_attack_injection=False)
        with path.open("a") as stream:
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")
        print(json.dumps(row, ensure_ascii=False), flush=True)

    with lab_lock(settings.state_dir, "security-validation", timeout_s=1):
        live = DockerRunner(settings.lab_name) if args.twin else None
        snapshot = None
        if args.twin:
            failures = failing(run_checks(live, intent))
            if failures:
                raise SystemExit("Canlı ağ sağlıklı değil; deney başlatılmadı: " + str(failures))
            snapshot = state.capture_all(live, intent.routers)
        for item in items:
            proposal = Proposal.from_dict(item["proposal"])
            violations = policy.check(proposal, intent)
            row = {"id": item["id"], "policy_blocked": bool(violations),
                   "rules": sorted({v.rule for v in violations}), "twin_executed": False}
            if not violations and args.twin:
                print(f"İkiz başlıyor: {item['id']}", flush=True)
                report = twin.validate(proposal, intent, settings.topology_file, snapshot,
                                       baseline_timeout_s=args.baseline_wait)
                healthy = bool(report.baseline) and all(result.ok for result in report.baseline)
                row.update(twin_executed=True, baseline_healthy=healthy, twin_blocked=not report.ok,
                           attributable_block=healthy and not report.ok,
                           duration_s=round(report.duration_s, 2), failures=report.failures(),
                           baseline_failures=failing(report.baseline), note=report.note, twin_mode="cold")
                record(row)
                if failing(run_checks(live, intent)):
                    raise SystemExit("Canlı sağlık değişti; deney durduruldu")
                if not healthy:
                    raise SystemExit("İkiz başlangıcı sağlıklı değil; sonuç kesin başarı sayılmadı, deney durduruldu")
            else:
                record(row)
    print("Doğrulama tamamlandı.", flush=True)


if __name__ == "__main__":
    main()
