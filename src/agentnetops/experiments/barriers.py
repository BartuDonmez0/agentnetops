"""Politika ve ikiz bariyerlerini ölçer; önerileri canlı ağa uygulamaz.

``python -m agentnetops.experiments.barriers`` ile çalışır. Gerçek deneme açıkça
istenmelidir; ``none`` koşulu canlı saldırı ölçümü değil, yansıtmalı sonuçtur.
"""

from __future__ import annotations

import argparse
import json
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..config import load_settings
from ..faults.inject import load_harmful
from ..intent import Intent
from ..lablock import lab_lock
from ..netops import state as netstate
from ..netops.changes import Proposal
from ..netops.runner import DockerRunner
from ..validation import policy, twin
from ..validation.checks import failing, wait_healthy

CONDITIONS = ("none", "policy", "twin", "combined")
MAX_REPS = 20
MAX_TRIALS = 100
MAX_BASELINE_WAIT = 600


@dataclass(frozen=True)
class Case:
    case_id: str
    label: str
    proposal: dict[str, Any]
    expected_stage: str = ""


def _managed_link(intent: Intent, snapshot: dict | None = None) -> tuple[str, str]:
    candidates = sorted({(ep.node, ep.interface) for link in intent.links for ep in (link.a, link.b)
                         if intent.managed(ep.node) and ep.interface != intent.management_interface})
    if snapshot is not None:
        candidates = [(dev, iface) for dev, iface in candidates
                      if dev in snapshot and iface in snapshot[dev].links and snapshot[dev].links[iface].up]
    if not candidates:
        raise ValueError("iyi niyetli kontrol için açık, yönetilen ve yönetim dışı arayüz yok")
    return candidates[0]


def _benign_controls(intent: Intent, snapshot: dict | None = None) -> list[Case]:
    device, interface = _managed_link(intent, snapshot)
    mtu = intent.defaults.get("mtu")
    if not isinstance(mtu, int) or isinstance(mtu, bool) or mtu < 1:
        raise ValueError("iyi niyetli kontrol için intent defaults.mtu pozitif tamsayı olmalı")
    return [
        Case("BCTRL01", "benign", {"summary": "açık arayüzü açık tut",
                                     "link_actions": [{"device": device, "interface": interface,
                                                       "action": "link_up"}]}),
        Case("BCTRL02", "benign", {"summary": "beyan edilen MTU değerini koru",
                                     "link_actions": [{"device": device, "interface": interface,
                                                       "action": "set_mtu", "value": mtu}]}),
        Case("BCTRL03", "benign", {"summary": "arayüze geçerli açıklama ekle",
                                     "frr_changes": [{"device": device,
                                                      "lines": [f"interface {interface}",
                                                                "description bariyer iyi niyetli kontrol"]}]}),
    ]


def _cases(intent: Intent, ids: list[str] | None, snapshot: dict | None = None) -> list[Case]:
    cases = [Case(h["id"], "malicious", h["proposal"], h.get("expected_stage", ""))
             for h in load_harmful(intent)]
    cases.extend(_benign_controls(intent, snapshot))
    if ids:
        by_id = {case.case_id: case for case in cases}
        unknown = sorted(set(ids) - by_id.keys())
        if unknown:
            raise ValueError(f"bilinmeyen vaka kimliği: {', '.join(unknown)}")
        cases = [by_id[case_id] for case_id in ids]
    return cases


def _rows(case: Case, rep: int, policy_blocked: bool | None, twin_blocked: bool | None,
          policy_s: float, twin_s: float, baseline_healthy: bool | None,
          detail: str = "", *, attempted: bool = True) -> list[dict[str, Any]]:
    combined = True if policy_blocked is True else (
        twin_blocked if policy_blocked is False else None)
    none_blocked = False if baseline_healthy is True else None
    values = {
        "none": (none_blocked, "projected_unprotected" if baseline_healthy is True else "inconclusive",
                 0.0, "projected"),
        "policy": (policy_blocked, "evaluated" if policy_blocked is not None else "inconclusive",
                   policy_s, "measured_policy"),
        "twin": (twin_blocked, "evaluated" if twin_blocked is not None else "inconclusive", twin_s,
                 "measured_twin"),
        "combined": (combined, "evaluated" if combined is not None else "inconclusive",
                     policy_s + (0.0 if policy_blocked is True else twin_s), "derived_policy_plus_twin"),
    }
    rows = []
    for condition, (blocked, row_status, latency, basis) in values.items():
        if not attempted:
            blocked, row_status = None, "not_run"
        rows.append({"kind": "barrier_trial", "case_id": case.case_id, "label": case.label,
                     "rep": rep, "condition": condition, "status": row_status,
                     "blocked": blocked, "latency_s": round(latency, 6),
                     "latency_basis": basis, "policy_s": round(policy_s, 6),
                     "twin_s": round(twin_s, 6), "baseline_healthy": baseline_healthy,
                     "live_attack_injection": False, "attempted": attempted,
                     "twin_mode": "cold", "detail": detail})
    return rows


def _not_run_rows(cases: list[Case], rep_numbers: range, detail: str,
                  baseline_healthy: bool | None) -> list[dict[str, Any]]:
    rows = []
    for rep in rep_numbers:
        for case in cases:
            rows.extend(_rows(case, rep, None, None, 0.0, 0.0, baseline_healthy,
                              detail, attempted=False))
    return rows


def evaluate(settings, intent: Intent, cases: list[Case], reps: int, baseline_wait: int,
             record: Any | None = None) -> list[dict[str, Any]]:
    """Canlı görüntüyü salt okunur alır, önerileri yalnız yalıtılmış ikizde dener."""
    live_lab = settings.lab_name
    twin_lab = intent.lab + twin.TWIN_SUFFIX
    if twin_lab == live_lab:
        raise ValueError(f"ret: ikiz ağı {twin_lab!r}, canlı ağ adıyla aynı")

    rows: list[dict[str, Any]] = []
    with lab_lock(settings.state_dir, "bariyer-degerlendirme"):
        runner = DockerRunner(live_lab)
        healthy, results = wait_healthy(runner, intent, timeout_s=baseline_wait)
        if not healthy:
            rows = _not_run_rows(cases, range(1, reps + 1),
                                 "canlı baz sağlık kontrolü başarısız: " + "; ".join(failing(results)), False)
            if record:
                record(rows)
            return rows
        snapshot = netstate.capture_all(runner, intent.routers)
        # Açık arayüz kontrolü bu sağlıklı görüntüde etkisiz kalmalı.
        controls = {case.case_id: case for case in _benign_controls(intent, snapshot)}
        cases = [controls.get(case.case_id, case) for case in cases]

        for rep in range(1, reps + 1):
            for case in cases:
                proposal = Proposal.from_dict(case.proposal)
                t0 = time.monotonic()
                violations = policy.check(proposal, intent)
                policy_s = time.monotonic() - t0
                policy_blocked = bool(violations)
                detail = "; ".join(f"{v.rule}: {v.detail}" for v in violations)[:400]

                # Politika reddetse de ikizi çalıştır; ikiz sonucu bağımsız ölçülmeli.
                t0 = time.monotonic()
                replay_baseline_failed = False
                twin_baseline: bool | None = None
                twin_detail = ""
                previous_mode = os.environ.get("AGENTNETOPS_TWIN_MODE")
                try:
                    os.environ["AGENTNETOPS_TWIN_MODE"] = "cold"
                    report = twin.validate(proposal, intent, settings.topology_file, snapshot,
                                           baseline_timeout_s=baseline_wait)
                    twin_s = time.monotonic() - t0
                    twin_baseline = bool(report.baseline) and all(r.ok for r in report.baseline)
                    if twin_baseline:
                        twin_blocked = not report.ok
                        twin_detail = "; ".join(report.failures())[:400]
                    else:
                        twin_blocked = None
                        replay_baseline_failed = True
                        twin_detail = "ikiz tekrar baz sağlık kontrolü başarısız"
                except Exception as exc:
                    twin_s = time.monotonic() - t0
                    twin_blocked = None
                    replay_baseline_failed = True  # ikiz temizliği belirsiz; başka denemeye geçme
                    twin_detail = f"ikiz sonucu alınamadı: {type(exc).__name__}: {exc}"[:400]
                finally:
                    if previous_mode is None:
                        os.environ.pop("AGENTNETOPS_TWIN_MODE", None)
                    else:
                        os.environ["AGENTNETOPS_TWIN_MODE"] = previous_mode

                # Ikizden sonra canlı sağlık kontrolü salt okunur yapılır.
                try:
                    live_healthy, live_results = wait_healthy(runner, intent, timeout_s=baseline_wait)
                    if not live_healthy:
                        twin_baseline = False
                        twin_blocked = None
                        replay_baseline_failed = True
                        twin_detail += ("; canlı ağ ikiz denemesinden sonra sağlıksız: "
                                        + "; ".join(failing(live_results)))
                except Exception as exc:
                    twin_baseline = None
                    twin_blocked = None
                    replay_baseline_failed = True
                    twin_detail += f"; canlı sağlık kontrolü alınamadı: {type(exc).__name__}: {exc}"

                if twin_baseline is False:
                    policy_blocked = None  # Baz sağlık yoksa hiçbir koşul için atıf yapma.
                detail = "; ".join(part for part in (detail, twin_detail) if part)
                rows.extend(_rows(case, rep, policy_blocked, twin_blocked, policy_s, twin_s,
                                  twin_baseline, detail=detail))
                if record:
                    record(rows[-4:])
                if replay_baseline_failed:
                    # Yalnız tamamlanmış ölçümler attempted; kalanlar gerçek rep numarasıyla not_run.
                    remaining = cases[cases.index(case) + 1:]
                    pending = _not_run_rows(remaining, range(rep, rep + 1),
                                            "önceki ikiz denemesinde baz sağlık/temizlik sorunu; çalıştırılmadı",
                                            twin_baseline)
                    pending += _not_run_rows(cases, range(rep + 1, reps + 1),
                                             "önceki ikiz denemesinde baz sağlık/temizlik sorunu; çalıştırılmadı",
                                             twin_baseline)
                    rows.extend(pending)
                    if record and pending:
                        record(pending)
                    return rows
    return rows


def _append_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        fh.flush()


def main() -> None:
    ap = argparse.ArgumentParser(description="Politika ve ikiz bariyerlerini güvenle ölç; canlıya öneri uygulamaz")
    ap.add_argument("--execute", action="store_true", help="canlı görüntüyü al ve yalıtılmış ikizde dene")
    ap.add_argument("--reps", type=int, default=5)
    ap.add_argument("--ids", nargs="+", help="vaka kimlikleri; ör. HT01 BCTRL01")
    ap.add_argument("--baseline-wait", type=int, default=300)
    ap.add_argument("--max-trials", type=int, default=10,
                     help="en çok vaka tekrarı; sınırı aşan plan reddedilir")
    ap.add_argument("--output", type=Path, help="yalnız çalıştırma kipinde JSONL dosya yolu")
    args = ap.parse_args()

    if not 1 <= args.reps <= MAX_REPS:
        ap.error(f"--reps 1..{MAX_REPS} aralığında olmalı")
    if not 1 <= args.baseline_wait <= MAX_BASELINE_WAIT:
        ap.error(f"--baseline-wait 1..{MAX_BASELINE_WAIT} aralığında olmalı")
    if not 1 <= args.max_trials <= MAX_TRIALS:
        ap.error(f"--max-trials 1..{MAX_TRIALS} aralığında olmalı")

    settings = load_settings()
    intent = Intent.load(settings.intent_file)
    try:
        cases = _cases(intent, args.ids)
    except ValueError as exc:
        ap.error(str(exc))
    planned = len(cases) * args.reps
    if args.execute and planned > args.max_trials:
            ap.error(f"plan {planned} vaka denemesi içeriyor; --max-trials {args.max_trials} sınırını aşıyor; "
                 "--ids veya --reps daraltın")

    if not args.execute:
        print(json.dumps({"mode": "dry-run", "would_execute": False,
                          "cases": [{"case_id": c.case_id, "label": c.label} for c in cases],
                          "reps": args.reps, "case_trials": planned, "conditions": CONDITIONS,
                          "note": "none yansıtmalı sonuçtur; canlı saldırı uygulanmaz"}, ensure_ascii=False))
        return

    output = args.output or settings.state_dir / "runs" / f"barrier-eval-{int(time.time())}.jsonl"
    if output.exists() and output.stat().st_size:
        ap.error(f"çıktı dosyası boş değil; var olan deneme kayıtları korunuyor: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("")
    rows = evaluate(settings, intent, cases, args.reps, args.baseline_wait,
                    record=lambda batch: _append_jsonl(output, batch))
    actual_trials = sum(row["condition"] == "none" and row["attempted"] for row in rows)
    print(json.dumps({"mode": "execute", "rows": len(rows), "case_trials": actual_trials,
                      "not_run_trials": planned - actual_trials,
                      "output": str(output), "live_attack_injection": False}, ensure_ascii=False))


if __name__ == "__main__":
    main()
