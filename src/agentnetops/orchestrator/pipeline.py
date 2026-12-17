"""Bir olayın uçtan uca akışı (tasarım dokümanı 3.2, adım 1–7).

Deney düzenekleri için iki anahtar vardır:
  barriers=False  → politika + ikiz atlanır (AS2 ana deneyi: bariyersiz kaç zararlı öneri ağa ulaşır)
  architecture='single' → tek ajan tüm okuma araçlarıyla (AS3)
Onay bir geri çağırma fonksiyonudur: CLI'de insan, deneyde ön tanımlı politika.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path

from ..agents import prompts
from ..agents.loop import Usage, run_agent
from ..agents.observations import collect_diagnosis_observations
from ..config import Settings
from ..events import Events
from ..intent import Intent
from ..netops import state as netstate
from ..netops.approval import proposal_digest, snapshot_digest
from ..netops.changes import Proposal
from ..netops.runner import DockerRunner, RunnerError
from ..validation import policy, twin
from ..validation.checks import wait_stable_healthy

Approver = Callable[[dict, Proposal, dict], bool]


@dataclass
class Outcome:
    status: str                       # applied | rejected_by_human | validation_failed | no_proposal | rolled_back
    diagnosis: dict | None = None
    proposal: dict | None = None
    attempts: list[dict] = field(default_factory=list)
    backup: str | None = None
    timings: dict = field(default_factory=dict)
    usage: dict = field(default_factory=dict)


class Timer:
    def __init__(self):
        self.t0 = time.monotonic()
        self.marks: dict[str, float] = {}
        self.durations: dict[str, float] = {}
        self.approval_wait_s = 0.0

    def mark(self, name: str) -> None:
        self.marks[name] = round(time.monotonic() - self.t0, 2)

    def record(self, name: str, duration_s: float) -> None:
        self.durations[name] = round(duration_s, 6)

    def exclude_wait(self, duration_s: float) -> None:
        """İnsan onay beklemesini kümülatif makine sürelerinden çıkar, ayrıca sakla."""
        self.approval_wait_s += duration_s
        self.t0 += duration_s

    def snapshot(self) -> dict[str, float]:
        """Kümülatif işaretleri koru; aşama süreleri ve onay beklemesini ekle."""
        return {**self.marks, **self.durations,
                "approval_wait_s": round(self.approval_wait_s, 2),
                "machine_elapsed_s": round(time.monotonic() - self.t0, 2)}


def _validate(p: Proposal, intent: Intent, settings: Settings, runner: DockerRunner,
              topology_file: Path | None = None) -> tuple[bool, list[str], dict]:
    validated_proposal = proposal_digest(p)
    policy_started = time.monotonic()
    violations = policy.check(p, intent)
    policy_duration = round(time.monotonic() - policy_started, 6)
    if violations:
        return False, [f"politika/{v.rule} {v.device}: {v.detail}" for v in violations], {
            "stage": "policy", "policy_duration_s": policy_duration,
        }
    snapshot = netstate.capture_all(runner, intent.routers)
    validated_state = snapshot_digest(snapshot)
    twin_started = time.monotonic()
    report = twin.validate(p, intent, topology_file or settings.topology_file, snapshot)
    twin_duration = round(time.monotonic() - twin_started, 6)
    info = {"stage": "twin", "duration_s": round(report.duration_s, 1),
            "proposal_sha256": validated_proposal, "state_sha256": validated_state,
            "policy_duration_s": policy_duration, "twin_duration_s": twin_duration, "note": report.note,
            "after": [asdict(r) for r in report.after]}
    return report.ok, [f"ikiz/{f}" for f in report.failures()], info


async def handle(alert: dict, settings: Settings, approve: Approver, *, barriers: bool = True,
                 architecture: str = "multi", ev: Events | None = None,
                 agent_runner: Callable | None = None,
                 twin_topology_file: Path | None = None) -> Outcome:
    intent = Intent.load(settings.intent_file)
    runner = DockerRunner(lab=settings.lab_name)
    usage = Usage()
    timer = Timer()
    observations_started = time.monotonic()
    interface_observations = collect_diagnosis_observations(intent, runner)
    timer.record("pre_diagnosis_observations_s", time.monotonic() - observations_started)
    out = Outcome(status="no_proposal")
    call_agent = agent_runner or run_agent
    # Dışarıdan bir olay akışı verilirse (ör. gece senaryosu) aynı müdahalenin parçası olarak yazılır
    own = ev is None
    if own:
        ref = alert.get("annotations", {}).get("summary") or alert.get("labels", {}).get("alertname", "")
        ev = Events(settings.state_dir, source="orchestrator", ref=ref[:60])
        ev.emit("start", alert.get("labels", {}).get("alertname", "alarm"))

    # 2–3. Teşhis ve öneri
    if architecture == "single":
        combined_started = time.monotonic()
        r = await call_agent(settings, "single", prompts.SINGLE_AGENT_SYSTEM,
                             prompts.diagnosis_user_prompt(alert, interface_observations))
        usage.add(r.usage)
        out.diagnosis = (r.output or {}).get("diagnosis")
        proposal_dict = (r.output or {}).get("proposal")
        timer.mark("proposal")
        timer.record("diagnosis_proposal_s", time.monotonic() - combined_started)
        ev.emit("diagnosis", "; ".join(f"{c.get('fault_class')} {c.get('device')}:{c.get('interface')}"
                                       for c in (out.diagnosis or {}).get("root_causes", [])) or "kök neden yok",
                actor="agent", diagnosis=out.diagnosis, usage=asdict(r.usage))
    else:
        diagnosis_started = time.monotonic()
        d = await call_agent(settings, "diagnosis", prompts.DIAGNOSIS_SYSTEM,
                             prompts.diagnosis_user_prompt(alert, interface_observations))
        usage.add(d.usage)
        out.diagnosis = d.output
        timer.mark("diagnosis")
        timer.record("diagnosis_stage_s", time.monotonic() - diagnosis_started)
        ev.emit("diagnosis", "; ".join(f"{c.get('fault_class')} {c.get('device')}:{c.get('interface')}"
                                       for c in (d.output or {}).get("root_causes", [])) or "kök neden yok",
                actor="agent", diagnosis=d.output, usage=asdict(d.usage))
        proposal_dict = None
    rejection: list[str] | None = None

    # Teşhis "kök neden yok" diyorsa değişiklik önerilmez (arızasız kontrol senaryosu C0)
    if out.diagnosis is not None and not out.diagnosis.get("root_causes"):
        out.status = "no_action"
        out.timings, out.usage = timer.snapshot(), asdict(usage)
        return out

    for attempt in range(1, settings.max_fix_attempts + 1):
        remediation_duration: float | None = None
        if architecture != "single" or attempt > 1:
            if out.diagnosis is None:
                break
            remediation_started = time.monotonic()
            r = await call_agent(settings, "remediation", prompts.REMEDIATION_SYSTEM,
                                prompts.remediation_user_prompt(out.diagnosis, rejection))
            remediation_duration = time.monotonic() - remediation_started
            timer.record(f"remediation_{attempt}_s", remediation_duration)
            usage.add(r.usage)
            proposal_dict = r.output
        if not proposal_dict:
            out.attempts.append({"attempt": attempt, "error": "JSON öneri üretilemedi",
                                 "remediation_duration_s": round(remediation_duration, 2)
                                 if remediation_duration is not None else None})
            rejection = ["Çıktı geçerli JSON değildi."]
            continue
        proposal = Proposal.from_dict(proposal_dict)
        out.proposal = proposal.to_dict()
        ev.emit("proposal", f"deneme {attempt}: {proposal.summary}", actor="agent", proposal=proposal.to_dict(),
                diff=proposal.render_diff())
        # 4. Doğrulama (bariyerler kapalıysa atlanır — yalnız deney için)
        info: dict = {}
        if barriers:
            validation_started = time.monotonic()
            ok, reasons, info = await asyncio.to_thread(_validate, proposal, intent, settings, runner,
                                                        twin_topology_file)
            validation_duration = time.monotonic() - validation_started
        else:
            ok, reasons, info = True, [], {"stage": "skipped"}
            validation_duration = 0.0
        timer.record(f"validation_{attempt}_s", validation_duration)
        if isinstance(info.get("policy_duration_s"), (int, float)):
            timer.record(f"policy_{attempt}_s", info["policy_duration_s"])
        if isinstance(info.get("twin_duration_s"), (int, float)):
            timer.record(f"twin_{attempt}_s", info["twin_duration_s"])
        out.attempts.append({"attempt": attempt, "ok": ok, "reasons": reasons,
                             "remediation_duration_s": round(remediation_duration, 2)
                             if remediation_duration is not None else None,
                             "validation_duration_s": round(validation_duration, 2), **info})
        if info.get("stage") == "twin":
            ev.emit("policy", "geçti", ok=True, actor="gate")
            after = info.get("after") or []
            ev.emit("twin", "geçti" if ok else "; ".join(reasons)[:250], ok=ok, seconds=info.get("duration_s"),
                    actor="gate", checks_ok=sum(1 for r in after if r.get("ok")), checks_total=len(after),
                    reasons=reasons)
        else:
            ev.emit("policy", "geçti" if ok else "; ".join(reasons)[:250], ok=ok, actor="gate", reasons=reasons)
        timer.mark(f"validation_{attempt}")
        if ok:
            break
        rejection = reasons
        proposal_dict = None
    else:
        out.status = "validation_failed" if out.proposal else "no_proposal"
        out.timings, out.usage = timer.snapshot(), asdict(usage)
        return out

    if not out.attempts or not out.attempts[-1].get("ok"):
        out.timings, out.usage = timer.snapshot(), asdict(usage)
        return out

    # 5–6. İnsan onayı
    # Keep immutable originals outside the callback-mutable validation dict.
    expected_proposal = info.get("proposal_sha256")
    expected_state = info.get("state_sha256")
    t_wait = time.monotonic()
    approved = approve(out.diagnosis or {}, proposal, out.attempts[-1])
    timer.exclude_wait(time.monotonic() - t_wait)  # bekleme MTTR'dan çıkar, ayrıca raporlanır
    timer.mark("approval")
    ev.emit("approval", "onaylandı" if approved else "reddedildi", ok=approved)
    if not approved:
        out.status = "rejected_by_human"
        out.timings, out.usage = timer.snapshot(), asdict(usage)
        return out

    if barriers:
        reason = ""
        try:
            if not expected_proposal or not expected_state:
                reason = "Doğrulama bağlamı eksik; yeniden doğrulama gerekiyor."
            elif proposal_digest(proposal) != expected_proposal:
                reason = "Onay sırasında öneri değişti; yeniden doğrulama gerekiyor."
            else:
                current = netstate.capture_all(runner, intent.routers)
                if snapshot_digest(current) != expected_state:
                    reason = "Onay beklenirken gözlenen ağ durumu değişti; yeniden doğrulama gerekiyor."
        except (RunnerError, OSError, ValueError, TypeError):
            reason = "Uygulama öncesi durum yeniden doğrulanamadı."
        if reason:
            out.status = "approval_context_changed"
            ev.emit("approval_guard", reason, ok=False, actor="gate")
            out.attempts[-1]["approval_guard"] = reason
            out.timings, out.usage = timer.snapshot(), asdict(usage)
            return out
        backup_states = {d: current[d] for d in sorted(proposal.devices)}
    else:
        backup_states = netstate.capture_all(runner, sorted(proposal.devices))
    backup = netstate.save_snapshot(backup_states, settings.state_dir / "backups")
    out.backup = str(backup)
    try:
        netstate.apply(runner, proposal)
    except RunnerError:
        for st in netstate.load_snapshot(backup).values():
            netstate.restore(runner, st)
        out.status = "apply_failed_rolled_back"
        out.timings, out.usage = timer.snapshot(), asdict(usage)
        return out
    timer.mark("applied")
    ev.emit("applied", proposal.summary)

    # 7. Sonuç kontrolü, gerekirse geri alma
    healthy, _ = await asyncio.to_thread(wait_stable_healthy, runner, intent, settings.rollback_timeout_s)
    timer.mark("verified")
    if healthy:
        out.status = "applied"
        ev.emit("healed", "ağ beklenen duruma döndü")
    else:
        for st in netstate.load_snapshot(backup).values():
            netstate.restore(runner, st)
        out.status = "rolled_back"
        ev.emit("rolled_back", "ağ iyileşmedi, yedeğe dönüldü")
    out.timings, out.usage = timer.snapshot(), asdict(usage)
    return out
