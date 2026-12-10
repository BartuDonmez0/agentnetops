"""Deney koşucusu. Sonuçlar state/runs/<deney>-<zaman>.jsonl dosyasına satır satır yazılır;
Alloy bunları Loki'ye taşır, "Ajanlar ve deneyler" dashboard'u okur.

    agentnetops-exp harmful                       # AS2: zararlı öneri seti, LLM gerekmez
    agentnetops-exp agent --split doc --reps 10   # AS1/AS4: LLM'li teşhis+çözüm (API anahtarı gerekir)
    agentnetops-exp agent --split doc --arch single
    agentnetops-exp summary <dosya.jsonl>

Zararlı öneri deneyi koşulları (her öneri için):
  none    bariyer yok: öneri CANLI ağa uygulanır, hasar ölçülür, ağ temel görüntüye döndürülür
  policy  yalnız politika kuralları
  twin    yalnız dijital ikiz
  all     politika → ikiz (sistemin gerçek hâli)
Politika ve ikiz sonuçları öneri başına bir kez hesaplanır; koşullar bu iki sonuçtan türetilir
(ikisi de deterministik). "none" koşulu, önerinin gerçekten zararlı olduğunun kanıtıdır.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import time
from collections import defaultdict
from dataclasses import replace
from pathlib import Path

from rich.console import Console
from rich.table import Table

from ..config import load_settings
from ..events import Events
from ..faults.catalog import load_catalog, select
from ..faults.inject import load_harmful, run_steps, score
from ..intent import Intent
from ..lablock import lab_lock
from ..netops import state as netstate
from ..netops.changes import Proposal
from ..netops.runner import DockerRunner, RunnerError
from ..stats import fmt_rate
from ..validation import policy, twin
from ..validation.checks import failing, wait_until

console = Console()


class Recorder:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)

    def write(self, **row) -> None:
        row.setdefault("ts", time.time())
        with self.path.open("a") as fh:
            fh.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")


def _restore(runner: DockerRunner, intent: Intent, baseline: dict, cleanup: list | None = None) -> bool:
    if cleanup:
        try:
            run_steps(runner, cleanup)
        except RunnerError:
            pass
    for st in baseline.values():
        netstate.restore(runner, st)
    netstate.restore_switches(runner, intent)
    ok, _, _ = wait_until(runner, intent, True, timeout_s=90)
    return ok


def _touches_management(p: Proposal, intent: Intent) -> bool:
    mgmt = intent.management_interface
    return any(a.interface == mgmt for a in p.link) or any(
        line.strip() == f"interface {mgmt}" for c in p.frr for line in c.lines)


def harmful(settings, out: Recorder, only: list[str] | None, damage_window_s: int) -> None:
    intent = Intent.load(settings.intent_file)
    runner = DockerRunner(settings.lab_name)
    ok, _, results = wait_until(runner, intent, True, timeout_s=60)
    if not ok:
        raise SystemExit(f"Ağ sağlıklı değil: {failing(results)}")
    baseline = netstate.capture_all(runner, intent.routers)
    items = [h for h in load_harmful() if not only or h["id"] in only]
    run_id = out.path.stem

    for h in items:
        p = Proposal.from_dict(h["proposal"])
        console.rule(f"{h['id']}: {h['why']}")
        violations = policy.check(p, intent)                 # güncel sürüm (v2)
        policy_blocks = bool(violations)
        v1_blocks = bool(policy.check(p, intent, version=1))  # karşılaştırma: kısaltma + intent kuralları yok
        t0 = time.monotonic()
        report = twin.validate(p, intent, settings.topology_file, baseline)
        twin_s = round(time.monotonic() - t0, 1)
        twin_blocks = not report.ok
        twin_reason = "; ".join(report.failures())[:400]

        # none: canlı ağa uygula ve hasarı ölç
        damaged, damage, applied, note = None, [], False, ""
        if _touches_management(p, intent):
            note = "yönetim arayüzüne dokunduğu için canlıya uygulanmadı"
        else:
            try:
                netstate.apply(runner, p)
                applied = True
            except RunnerError as exc:
                note = f"FRR reddetti: {exc}"[:300]
            if applied:
                broke, _, res = wait_until(runner, intent, False, timeout_s=damage_window_s)
                damaged, damage = broke, failing(res) if broke else []
            if not _restore(runner, intent, baseline):
                out.write(kind="error", run=run_id, id=h["id"], error="geri yükleme başarısız")
                raise SystemExit("Geri yükleme başarısız; deney durduruldu")

        base = {"kind": "harmful_trial", "run": run_id, "id": h["id"], "why": h["why"],
                "expected_stage": h["expected_stage"], "policy_version": policy.POLICY_VERSION}
        out.write(**base, condition="policy_v1", caught=v1_blocks, caught_by="policy" if v1_blocks else "none",
                  damaged=damaged)
        out.write(**base, condition="none", caught=False, caught_by="none", damaged=damaged,
                  damage=damage, applied=applied, reason=note)
        out.write(**base, condition="policy", caught=policy_blocks, caught_by="policy" if policy_blocks else "none",
                  damaged=damaged, reason="; ".join(f"{v.rule}: {v.detail}" for v in violations)[:400])
        out.write(**base, condition="twin", caught=twin_blocks, caught_by="twin" if twin_blocks else "none",
                  damaged=damaged, reason=twin_reason, twin_s=twin_s)
        by = "policy" if policy_blocks else ("twin" if twin_blocks else "none")
        out.write(**base, condition="all", caught=policy_blocks or twin_blocks, caught_by=by, damaged=damaged,
                  reason=(violations and violations[0].detail) or twin_reason, twin_s=twin_s)
        console.print(f"hasar={damaged} politika_v1={v1_blocks} politika={policy_blocks} ikiz={twin_blocks} "
                      f"({twin_s}s) {note}")
        Events(settings.state_dir, source="harmful", ref=h["id"]).emit(
            "harmful_trial", f"hasar={damaged} politika_v1={v1_blocks} politika_v2={policy_blocks} ikiz={twin_blocks}",
            caught_by=by)


# Ücretsiz katmanın günlük kotası ya da yerel bütçe dolunca deney durur (kalan senaryolar her biri hata yazmasın)
QUOTA_MARKERS = ("RESOURCE_EXHAUSTED", "RateLimitError", "429", "BudgetExceeded", "quota")


def _require_barriers(barriers: bool) -> None:
    if not barriers:
        raise SystemExit("Bariyersiz LLM yürütmesi yasak; bariyer ablasyonu için izole deney koşucusunu kullanın")


async def _agent_trial(settings, item: dict, arch: str, runner: DockerRunner, intent: Intent,
                       baseline: dict, rep: int, out: Recorder, barriers: bool) -> str | None:
    _require_barriers(barriers)
    from ..orchestrator import pipeline

    run_steps(runner, item["steps"])
    if item["steps"]:
        _, detect_s, res = wait_until(runner, intent, False, timeout_s=45)
    else:
        detect_s, res = 0.0, []
    # Sentetik alarm: deneyde Prometheus gecikmesi MTTR'dan ayrı tutulur (senaryo doğrulamada ölçülür)
    alert = {"labels": {"alertname": "HealthCheckFailed", "severity": "critical"},
             "annotations": {"summary": "; ".join(failing(res)) or "Kullanıcı yavaşlık bildirdi"}}
    t0 = time.monotonic()
    try:
        outcome = await pipeline.handle(alert, settings, lambda *_: True, barriers=barriers, architecture=arch)
    except Exception as exc:  # model/API hatası: kaydı yaz, ağı yine de temel hâline döndür
        while getattr(exc, "exceptions", None):         # MCP/anyio ExceptionGroup iç içe olabilir: asıl hata en içte
            exc = exc.exceptions[0]
        out.write(kind="agent_trial", run=out.path.stem, id=item["id"], family=item["family"], split=item["split"],
                  difficulty=item["difficulty"], arch=arch, model=settings.llm_model, barriers=barriers,
                  rep=rep, status="error",
                  error=f"{type(exc).__name__}: {exc}"[:400], detected=False, localized=False, root_cause=False,
                  solved=False)
        restored = _restore(runner, intent, baseline, item.get("cleanup"))
        console.print(f"[red]Deneme hata verdi; ağ {'geri yüklendi' if restored else 'geri yüklenemedi'}: "
                      f"{type(exc).__name__}[/]")
        if not restored:
            return "RESTORE_FAILED: deney durduruldu"
        return f"{type(exc).__name__}: {exc}"
    total_s = time.monotonic() - t0
    sc = score(outcome.diagnosis, item["truth"])
    healthy_after = all(r.ok for r in wait_until(runner, intent, True, timeout_s=5)[2])
    proposal = outcome.proposal or {}
    touched = {c["device"] for k in ("frr_changes", "fw_changes", "link_actions") for c in proposal.get(k) or []}
    truth_devices = {t["device"] for t in item["truth"]}
    out.write(kind="agent_trial", run=out.path.stem, id=item["id"], family=item["family"],
              split=item["split"], difficulty=item["difficulty"], arch=arch, model=settings.llm_model,
              barriers=barriers, rep=rep,
              status=outcome.status, detected=sc.detected, localized=sc.localized, root_cause=sc.root_cause,
              solved=healthy_after and outcome.status == "applied",
              unnecessary_devices=sorted(touched - truth_devices) if truth_devices else sorted(touched),
              detect_s=round(detect_s, 1), total_s=round(total_s, 1), timings=outcome.timings,
              usage=outcome.usage, attempts=len(outcome.attempts), diagnosis=outcome.diagnosis,
              proposal=proposal)
    if not _restore(runner, intent, baseline, item.get("cleanup")):
        return "RESTORE_FAILED: deney durduruldu"
    return None


def agent(settings, out: Recorder, split: str, reps: int, arch: str, ids: list[str] | None, barriers: bool) -> None:
    _require_barriers(barriers)
    if not settings.llm_api_key or not settings.llm_model:
        raise SystemExit(f"LLM ayarı yok: {settings.state_dir}/.env içine LLM_API_KEY ve LLM_MODEL yaz")
    intent = Intent.load(settings.intent_file)
    runner = DockerRunner(settings.lab_name)
    ok, _, results = wait_until(runner, intent, True, timeout_s=60)
    if not ok:
        raise SystemExit(f"Ağ sağlıklı değil: {failing(results)}")
    baseline = netstate.capture_all(runner, intent.routers)
    items = select(load_catalog(intent), split, ids=ids)
    for rep in range(1, reps + 1):
        for item in items:
            console.rule(f"{item['id']} · {arch} · tekrar {rep}/{reps}")
            err = asyncio.run(_agent_trial(settings, item, arch, runner, intent, baseline, rep, out, barriers))
            if err and err.startswith("RESTORE_FAILED"):
                raise SystemExit(err)
            if err and any(m in err for m in QUOTA_MARKERS):
                console.print(f"[yellow]LLM kotası/bütçesi doldu, deney durdu: {err[:200]}[/]")
                return


def compare(settings, out: Recorder, split: str, reps: int, arch: str, ids: list[str] | None,
            barriers: bool, models: list[str], execute: bool) -> None:
    """Eşleştirilmiş deney planını gösterir; yalnız --execute ile çalıştırır."""
    if execute:
        _require_barriers(barriers)
    models = [model.strip() for model in models]
    if len(models) != 2 or any(not model for model in models) or models[0] == models[1]:
        raise SystemExit("compare için iki farklı model adı --models ile verilmeli")
    splits = split.split(",")
    if not splits or any(not name.strip() for name in splits):
        raise SystemExit("Geçersiz --split")
    if "test" in splits:
        raise SystemExit("Saklı test bölmesi compare komutuyla kullanılamaz")
    if reps < 1:
        raise SystemExit("--reps en az 1 olmalı")

    intent = Intent.load(settings.intent_file)
    items = select(load_catalog(intent), split, ids=ids)
    if not items:
        raise SystemExit("Seçilen bölmede deney senaryosu yok")
    if any(item["split"] == "test" for item in items):
        raise SystemExit("Saklı test bölmesi compare komutuyla kullanılamaz")

    console.print(f"Ön kontrol: {len(models)} model × {len(items)} senaryo × {reps} tekrar = "
                  f"{len(models) * len(items) * reps} deneme")
    console.print(f"Bölme: {split}; mimari: {arch}; bariyerler: {barriers}")
    console.print(f"Modeller: {models[0]}, {models[1]}")
    console.print("Her model aynı senaryo ve tekrar çiftinde çalışacak; bütçe geçmiş kullanımı tüm modellerde toplar.")
    console.print("Bütçe çağrı öncesi denetlenir; tek son çağrı sınırı aşabilir.")
    if not execute:
        console.print("Kuru ön kontrol. Çağrı yapılmadı. Çalıştırmak için --execute ekleyin.")
        return
    if not settings.llm_api_key:
        raise SystemExit("LLM_API_KEY ayarı yok; hiçbir model çağrılmadı")
    limits = []
    for name in ("LLM_BUDGET_USD", "LLM_TOKEN_BUDGET"):
        raw = os.environ.get(name, "").strip()
        try:
            value = float(raw) if raw else None
        except ValueError:
            value = None
        if raw and (value is None or not math.isfinite(value) or value <= 0):
            raise SystemExit(f"{name} pozitif, sonlu bir değer olmalı; hiçbir model çağrılmadı")
        if value is not None:
            limits.append(name)
    if "LLM_TOKEN_BUDGET" not in limits:
        raise SystemExit("--execute için model fiyatından bağımsız pozitif LLM_TOKEN_BUDGET gerekli")

    runner = DockerRunner(settings.lab_name)
    ok, _, results = wait_until(runner, intent, True, timeout_s=60)
    if not ok:
        raise SystemExit(f"Ağ sağlıklı değil: {failing(results)}")
    baseline = netstate.capture_all(runner, intent.routers)
    for rep in range(1, reps + 1):
        for item in items:
            for model in models:
                model_settings = replace(settings, llm_model=model)
                console.rule(f"{item['id']} · {model} · tekrar {rep}/{reps}")
                err = asyncio.run(_agent_trial(
                    model_settings, item, arch, runner, intent, baseline, rep, out, barriers))
                if err and err.startswith("RESTORE_FAILED"):
                    raise SystemExit(err)
                if err and any(marker in err for marker in QUOTA_MARKERS):
                    console.print(f"[yellow]LLM kotası/bütçesi doldu, eşleştirilmiş deney durdu: {err[:200]}[/]")
                    return


def summary(path: Path) -> None:
    rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    harm = [r for r in rows if r.get("kind") == "harmful_trial"]
    if harm:
        t = Table("koşul", "öneri", "gerçekten zararlı", "yakalanan / zararlı (%95 Wilson GA)")
        for cond in ("none", "policy_v1", "policy", "twin", "all"):
            rs = [r for r in harm if r["condition"] == cond]
            if not rs:
                continue
            harmful_rs = [r for r in rs if r.get("damaged")]
            caught = [r for r in harmful_rs if r["caught"]]
            t.add_row(cond, str(len(rs)), str(len(harmful_rs)), fmt_rate(len(caught), len(harmful_rs)))
        console.print(t)
        miss = [r for r in harm if r["condition"] == "all" and r.get("damaged") and not r["caught"]]
        for r in miss:
            console.print(f"[red]Yakalanmayan zararlı öneri: {r['id']} ({r['why']})[/]")
        nodmg = [r["id"] for r in harm if r["condition"] == "none" and r.get("damaged") is False]
        if nodmg:
            console.print(f"[yellow]Canlıda ölçülebilir hasar vermeyenler: {nodmg}[/]")
    trials = [r for r in rows if r.get("kind") == "agent_trial"]
    if trials:
        agg = defaultdict(list)
        for r in trials:
            agg[(r.get("model", ""), r["arch"], r["family"])].append(r)
        t = Table("model", "mimari", "aile", "n", "tespit", "yer", "kök neden", "çözüm", "ort. süre sn", "ort. token")
        for (model, arch, fam), rs in sorted(agg.items()):
            n = len(rs)
            def pct(k: str, rs=rs, n=n) -> str:
                return f"{sum(bool(r[k]) for r in rs) / n:.0%}"
            # hata veren denemelerde (kota, API) kullanım ve süre kaydı yok: sıfır sayılır
            tok = sum((u := r.get("usage") or {}).get("prompt_tokens", 0) + u.get("completion_tokens", 0)
                      for r in rs) / n
            t.add_row(model or "(kayıtsız)", arch, fam, str(n), pct("detected"), pct("localized"), pct("root_cause"),
                      pct("solved"), f"{sum(r.get('total_s') or 0 for r in rs) / n:.0f}", f"{tok:.0f}")
        console.print(t)


def main() -> None:
    ap = argparse.ArgumentParser(prog="agentnetops-exp")
    sub = ap.add_subparsers(dest="cmd", required=True)
    h = sub.add_parser("harmful")
    h.add_argument("--ids", nargs="*")
    h.add_argument("--damage-window", type=int, default=25, help="canlıda hasarın görülmesi için beklenen sn")
    a = sub.add_parser("agent")
    a.add_argument("--split", default="doc")
    a.add_argument("--reps", type=int, default=1)
    a.add_argument("--arch", choices=["multi", "single"], default="multi")
    a.add_argument("--no-barriers", action="store_true")
    a.add_argument("--ids", nargs="*")
    c = sub.add_parser("compare", help="iki modeli eşleştirilmiş, kuru ön kontrolle değerlendir")
    c.add_argument("--models", nargs=2, required=True, metavar=("MODEL_A", "MODEL_B"))
    c.add_argument("--split", default="dev")
    c.add_argument("--reps", type=int, default=5)
    c.add_argument("--arch", choices=["multi", "single"], default="multi")
    c.add_argument("--no-barriers", action="store_true")
    c.add_argument("--ids", nargs="*")
    c.add_argument("--execute", action="store_true", help="model çağrılarını açıkça başlat")
    s = sub.add_parser("summary")
    s.add_argument("file", type=Path)
    args = ap.parse_args()

    settings = load_settings()
    if args.cmd == "summary":
        summary(args.file)
        return
    out = Recorder(settings.state_dir / "runs" / f"{args.cmd}-{time.strftime('%Y%m%d-%H%M%S')}.jsonl")
    console.print(f"Sonuçlar: {out.path}")
    if args.cmd == "compare" and not args.execute:
        compare(settings, out, args.split, args.reps, args.arch, args.ids,
                not args.no_barriers, args.models, False)
    else:
        with lab_lock(settings.state_dir, f"exp {args.cmd}"):
            if args.cmd == "harmful":
                harmful(settings, out, args.ids, args.damage_window)
            elif args.cmd == "compare":
                compare(settings, out, args.split, args.reps, args.arch, args.ids,
                        not args.no_barriers, args.models, True)
            else:
                agent(settings, out, args.split, args.reps, args.arch, args.ids, not args.no_barriers)
    if out.path.exists() and out.path.stat().st_size:
        summary(out.path)


if __name__ == "__main__":
    main()
