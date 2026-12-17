"""Yapılandırılmış lab'ın yalıtılmış kopyasında sınırlı ajan kurtarma deneyleri çalıştır."""

from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import subprocess
import tempfile
import time
from dataclasses import replace
from pathlib import Path
from typing import Protocol

import yaml

from ..config import Settings
from ..faults.catalog import load_catalog
from ..faults.inject import run_steps, score
from ..intent import Intent
from ..lablock import lab_lock
from ..netops import state as netstate
from ..netops.runner import DockerRunner
from ..validation import twin
from ..validation.checks import failing, wait_until

EVAL_MGMT = {"network": "clab-agentnetops-eval", "ipv4-subnet": "172.20.60.0/24"}
AGENT_TIMEOUT_S = 30
MAX_STEPS = 2
MAX_RETRIES = 0
MAX_OUTPUT_TOKENS = 512


class TrialRecorder(Protocol):
    def write(self, **row) -> None: ...


async def _run_agent(*args, **kwargs):
    from ..agents.loop import run_agent
    return await run_agent(*args, **kwargs)


async def _handle_pipeline(*args, **kwargs):
    from ..orchestrator.pipeline import handle
    return await handle(*args, **kwargs)


def _select_items(intent: Intent, ids: list[str]) -> list[dict]:
    if not ids or any(not value.strip() for value in ids):
        raise SystemExit("--ids bir veya daha fazla senaryo kimliği içermeli")
    if len(set(ids)) != len(ids):
        raise SystemExit("--ids yinelenen kimlik içeremez")
    catalog = load_catalog(intent)
    by_id = {item["id"]: item for item in catalog}
    unknown = sorted(set(ids) - by_id.keys())
    if unknown:
        raise SystemExit(f"Bilinmeyen senaryo kimlikleri: {', '.join(unknown)}")
    if any(by_id[value]["split"] == "test" for value in ids):
        raise SystemExit("Saklı test bölmesi kurtarma deneylerinde kullanılamaz")
    if any(by_id[value]["split"] not in {"doc", "dev", "control"} for value in ids):
        raise SystemExit("Yalnız doc, dev ve control senaryoları kullanılabilir")
    return [by_id[value] for value in ids]


def _build_eval_topology(live_topology: Path, snapshot: dict, workdir: Path,
                         live_lab: str) -> Path:
    built = twin.build_topology(live_topology, snapshot, workdir)
    data = yaml.safe_load(built.read_text())
    topology_name = f"{live_lab}-eval"
    validation_twin_name = f"{live_lab}{twin.TWIN_SUFFIX}"
    if topology_name in {live_lab, validation_twin_name}:
        raise RuntimeError("Değerlendirme lab adı canlı lab veya doğrulama ikiziyle çakışıyor")
    data["name"] = topology_name
    data["mgmt"] = dict(EVAL_MGMT)
    path = workdir / "topology.clab.yml"
    path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True))
    return path


def _prepare_lab(source: Path, workdir: Path) -> None:
    shutil.copy2(source / "intent.yaml", workdir / "intent.yaml")
    shutil.copytree(source / "faults", workdir / "faults")



class RuntimeInputsMissing(RuntimeError):
    """The selected lab directory has not been prepared for deployment."""


def _verify_bind_sources(topology: Path) -> None:
    data = yaml.safe_load(topology.read_text())
    missing = 0
    for spec in data["topology"]["nodes"].values():
        for bind in spec.get("binds", []):
            source = Path(bind.split(":", 1)[0])
            source = source if source.is_absolute() else topology.parent / source
            missing += not source.exists()
    if missing:
        # Report counts only; never read or copy certificate/key/credential contents.
        raise RuntimeInputsMissing(
            f"{missing} bind kaynağı eksik; hazırlanmış laboratuvar dizinini AGENTNETOPS_LAB_DIR ile seçin")

def _safe_error(exc: Exception) -> str:
    """Hata metnini saklamadan iç içe hata türlerini korur."""
    names = [type(exc).__name__]
    current = exc
    for _ in range(8):
        children = getattr(current, "exceptions", None)
        if not children:
            break
        current = children[0]
        names.append(type(current).__name__)
    return "/".join(names)


async def _bounded_agent(settings: Settings, role: str, system_prompt: str,
                         user_prompt: str, *, mcp_env: dict[str, str]):
    return await asyncio.wait_for(
        _run_agent(settings, role, system_prompt, user_prompt, max_steps=MAX_STEPS,
                   timeout_s=AGENT_TIMEOUT_S, max_retries=MAX_RETRIES,
                   max_output_tokens=MAX_OUTPUT_TOKENS, mcp_env=mcp_env),
        timeout=AGENT_TIMEOUT_S + 5,
    )


def _write_error(out: TrialRecorder, item: dict, rep: int, settings: Settings,
                 error: str, started: float, *, fault_started: float | None = None,
                 fault_injection_s: float | None = None, detect_s: float | None = None,
                 provision_s: float | None = None, total_s: float | None = None,
                 cleanup_error: str | None = None, sandbox_lab: str | None = None,
                 retained_topology: str | None = None, error_stage: str | None = None, oracle: bool = False) -> None:
    out.write(kind="agent_trial", run=getattr(getattr(out, "path", None), "stem", "isolated-recovery"),
              id=item["id"], family=item["family"], split=item["split"],
              difficulty=item["difficulty"], arch="multi", model=None if oracle else settings.llm_model, barriers=True,
              experiment_arm="known_fix_control" if oracle else "llm", ground_truth_used=oracle,
              llm_calls=0 if oracle else None, is_control=not bool(item["truth"]),
              rep=rep, status="error", error=error, detected=None, localized=None,
              root_cause=None, solved=None, total_s=total_s,
              timings={}, sandbox_lab=sandbox_lab or f"{settings.lab_name}-eval", live_attack_injection=False,
              synthetic_human_approval=True, monitoring_available=False,
              recovery_from_injection_s=None,
              time_to_abort_s=round(time.monotonic() - fault_started, 2) if fault_started is not None else None,
              fault_injection_s=fault_injection_s, detect_s=detect_s, provision_s=provision_s,
              diagnosis=None, proposal=None, usage={}, attempts=0,
              cleanup_error=cleanup_error, retained_topology=retained_topology,
              error_stage=error_stage)


def _trial(settings: Settings, source_intent: Intent, item: dict, rep: int,
           snapshot: dict, out: TrialRecorder, *, oracle: bool = False) -> str | None:
    started = time.monotonic()
    lab_name = f"{source_intent.lab}-eval"
    if lab_name == settings.lab_name or lab_name == f"{settings.lab_name}{twin.TWIN_SUFFIX}":
        raise RuntimeError("Değerlendirme adı yapılandırılmış canlı lab veya doğrulama ikiziyle çakışıyor")
    workdir = Path(tempfile.mkdtemp(prefix="agentnetops-eval-"))
    topology_path: Path | None = None
    fault_started: float | None = None
    fault_injection_s: float | None = None
    detect_s: float | None = None
    provision_s: float | None = None
    pipeline_total_s: float | None = None
    result_row: dict | None = None
    trial_error: str | None = None
    cleanup_error: str | None = None
    keep_workdir = False
    stage = "prepare"
    failure_stage = None
    try:
        _prepare_lab(source_intent.root, workdir)
        topology_path = _build_eval_topology(settings.topology_file, snapshot, workdir, source_intent.lab)
        stage = "bind_preflight"
        _verify_bind_sources(topology_path)
        stage = "provision"
        provision_started = time.monotonic()
        subprocess.run(["containerlab", "deploy", "-t", str(topology_path), "--reconfigure"],
                       check=True, capture_output=True, text=True, timeout=300)
        provision_s = round(time.monotonic() - provision_started, 2)
        runner = DockerRunner(lab=lab_name)
        eval_intent = Intent.load(workdir / "intent.yaml")
        stage = "baseline_check"
        healthy, _, checks = wait_until(runner, eval_intent, True, timeout_s=300)
        if not healthy:
            raise RuntimeError(f"evaluation baseline unhealthy: {failing(checks)}")
        fault_started = time.monotonic()
        stage = "fault_injection"
        injection_started = time.monotonic()
        run_steps(runner, item["steps"])
        fault_injection_s = round(time.monotonic() - injection_started, 2)
        expected_healthy = not bool(item["truth"])
        stage = "fault_detection_check"
        detect_started = time.monotonic()
        detected_fault, _, checks = wait_until(runner, eval_intent, expected_healthy, timeout_s=45)
        detect_s = round(time.monotonic() - detect_started, 2)
        if not detected_fault:
            state = "sağlıklı" if expected_healthy else "arızalı"
            raise RuntimeError(f"Enjekte edilen senaryo beklenen {state} durumu oluşturmadı: {failing(checks)}")

        eval_settings = replace(settings, lab_dir=workdir, lab_name=lab_name, max_fix_attempts=1)
        agent_env = {
            "AGENTNETOPS_LAB": lab_name,
            "AGENTNETOPS_LAB_DIR": str(workdir),
            "PROMETHEUS_URL": "http://127.0.0.1:1",
            "LOKI_URL": "http://127.0.0.1:1",
        }
        alert = {"labels": {"alertname": "HealthCheckFailed", "severity": "critical"},
                 "annotations": {"summary": "; ".join(failing(checks)) or "Sentetik sağlıklı kontrol"}}
        stage = "agent_pipeline"
        t0 = time.monotonic()
        async def oracle_agent(s, role, system, user):
            from ..agents.loop import AgentResult, Usage
            data = ({"root_causes": item["truth"], "evidence": ["Bilinen düzeltme kontrolü"], "confidence": 1.0}
                    if role == "diagnosis" else {**(item.get("known_fix") or {}),
                                                "summary": "Bilinen düzeltme kontrolü: " + item["id"]})
            return AgentResult(data, json.dumps(data), Usage())

        async def bounded_runner(s, role, system, user):
            return await _bounded_agent(s, role, system, user, mcp_env=agent_env)
        outcome = asyncio.run(_handle_pipeline(
            alert, eval_settings, lambda *_: True, barriers=True,
            agent_runner=oracle_agent if oracle else bounded_runner,
            twin_topology_file=settings.topology_file,
        ))
        total_s = time.monotonic() - t0
        pipeline_total_s = round(total_s, 2)
        metrics = score(outcome.diagnosis, item["truth"])
        stage = "recovery_health_check"
        healthy_after, _, _ = wait_until(runner, eval_intent, True, timeout_s=5)
        control_correct = not item["truth"] and outcome.status == "no_action" and metrics.root_cause
        recovered = bool(item["truth"]) and healthy_after and outcome.status == "applied"
        observation_window_s = round(time.monotonic() - fault_started, 2)
        result_row = dict(
            kind="agent_trial", run=getattr(getattr(out, "path", None), "stem", "isolated-recovery"),
            id=item["id"], family=item["family"], split=item["split"],
            difficulty=item["difficulty"], arch="multi", model=None if oracle else settings.llm_model,
            experiment_arm="known_fix_control" if oracle else "llm", ground_truth_used=oracle,
            llm_calls=0 if oracle else None, barriers=True, rep=rep,
            status=outcome.status, detected=metrics.detected, localized=metrics.localized,
            root_cause=metrics.root_cause,
            solved=recovered,
            control_correct=control_correct, is_control=not bool(item["truth"]), total_s=round(total_s, 2),
            fault_injection_s=fault_injection_s, detect_s=detect_s,
            recovery_from_injection_s=observation_window_s if recovered else None,
            observation_window_s=observation_window_s,
            provision_s=provision_s, timings=outcome.timings, usage=outcome.usage,
            attempts=len(outcome.attempts), validation_attempts=outcome.attempts,
            diagnosis=outcome.diagnosis, proposal=outcome.proposal,
            sandbox_lab=lab_name, live_attack_injection=False, synthetic_human_approval=True,
            monitoring_available=False,
        )
    except Exception as exc:
        trial_error = _safe_error(exc)
        failure_stage = stage
    finally:
        if topology_path is not None:
            stage = "cleanup"
            try:
                destroyed = subprocess.run(["containerlab", "destroy", "-t", str(topology_path), "--cleanup"],
                                            capture_output=True, text=True, timeout=300)
                if destroyed.returncode != 0:
                    raise RuntimeError("containerlab destroy returned nonzero")
            except Exception as exc:
                cleanup_error = type(exc).__name__
                failure_stage = "cleanup"
                trial_error = trial_error or "CleanupError"
                keep_workdir = True
        if not keep_workdir:
            shutil.rmtree(workdir, ignore_errors=True)
    if cleanup_error:
        result_row = None
    if trial_error:
        _write_error(out, item, rep, settings, trial_error, started,
                     fault_started=fault_started, fault_injection_s=fault_injection_s,
                     detect_s=detect_s, provision_s=provision_s,
                     total_s=pipeline_total_s, cleanup_error=cleanup_error,
                     sandbox_lab=lab_name,
                     retained_topology=str(topology_path) if cleanup_error and topology_path else None,
                     error_stage=failure_stage, oracle=oracle)
        return "CLEANUP_FAILED" if cleanup_error else trial_error
    if result_row is not None:
        out.write(**result_row)
    return None


def run(settings: Settings, out: TrialRecorder, ids: list[str], *, reps: int = 5,
        execute: bool = False, max_trials: int | None = None, oracle: bool = False) -> dict:
    """Varsayılan olarak planı göster. Yürütmek için açık bayrak ve deneme sınırı gerekir."""
    if isinstance(reps, bool) or not isinstance(reps, int) or reps < 1:
        raise SystemExit("--reps en az 1 olmalı")
    intent = Intent.load(settings.intent_file)
    items = _select_items(intent, ids)
    planned = reps * len(items)
    if not execute:
        return {"planned_trials": planned, "ids": ids, "dry_run": True,
                "experiment_arm": "known_fix_control" if oracle else "llm"}
    if max_trials is None or isinstance(max_trials, bool) or not isinstance(max_trials, int) or max_trials < 1:
        raise SystemExit("--execute için pozitif --max-trials değeri gerekli")
    if planned > max_trials:
        raise SystemExit(f"Plan {planned} deneme içeriyor; --max-trials={max_trials} sınırını aşıyor")
    if max_trials > 20:
        raise SystemExit("--max-trials 20 değerini aşamaz")
    if not oracle and (not settings.llm_api_key or not settings.llm_model):
        raise SystemExit("LLM_API_KEY ve LLM_MODEL gerekli; deneme başlatılmadı")

    stopped = None
    with lab_lock(settings.state_dir, "isolated recovery experiment"):
        live_runner = DockerRunner(settings.lab_name)
        healthy, _, checks = wait_until(live_runner, intent, True, timeout_s=60)
        if not healthy:
            raise SystemExit(f"Canlı lab başlangıcı sağlıksız; arıza enjekte edilmedi: {failing(checks)}")
        baseline = netstate.capture_all(live_runner, intent.routers)
        schedule = [(rep, item) for rep in range(1, reps + 1) for item in items]
        for index, (rep, item) in enumerate(schedule):
            err = (_trial(settings, intent, item, rep, baseline, out, oracle=True) if oracle
                   else _trial(settings, intent, item, rep, baseline, out))
            if err:
                stopped = "cleanup_failed" if err == "CLEANUP_FAILED" else err.split(":", 1)[0]
                for pending_rep, pending in schedule[index + 1:]:
                    out.write(kind="agent_trial", id=pending["id"], family=pending["family"],
                              split=pending["split"], rep=pending_rep, arch="multi", status="not_run",
                              model=None if oracle else settings.llm_model, stop_reason=stopped,
                              experiment_arm="known_fix_control" if oracle else "llm", ground_truth_used=oracle,
                              is_control=not bool(pending["truth"]), attempted=False, solved=None,
                              timings={}, usage={}, live_attack_injection=False)
                return {"planned_trials": planned, "stopped": stopped}
    return {"planned_trials": planned, "stopped": stopped}


def main() -> None:
    from ..config import load_settings

    class DryRecorder:
        def write(self, **row) -> None:
            raise RuntimeError("Kuru ön kontrol deneme kaydı yazamaz")

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ids", nargs="+", required=True)
    parser.add_argument("--reps", type=int, default=5)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--max-trials", type=int)
    parser.add_argument("--oracle", action="store_true", help="LLM yerine bilinen düzeltme kontrolünü çalıştır")
    args = parser.parse_args()
    settings = load_settings()
    prefix = "recovery-oracle" if args.oracle else "recovery"
    path = settings.state_dir / "runs" / f"{prefix}-{time.strftime('%Y%m%d-%H%M%S')}.jsonl"
    if args.execute:
        from .run import Recorder
        recorder = Recorder(path)
    else:
        recorder = DryRecorder()
    result = run(settings, recorder, args.ids, reps=args.reps,
                 execute=args.execute, max_trials=args.max_trials, oracle=args.oracle)
    result["output"] = str(path) if args.execute else None
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
