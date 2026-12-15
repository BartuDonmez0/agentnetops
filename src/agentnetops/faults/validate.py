"""Senaryo doğrulayıcı: ajanı denemeden önce senaryonun kendisinin doğru olduğunu kanıtlar.

Her örnek için dört kontrol:
  1. gözlemlenebilir  enjeksiyondan sonra en az bir sağlık testi kırmızı (kontrol C0'da: hepsi yeşil kalır)
  2. alarm            Prometheus'ta alarm çıkıyor mu, kaç saniyede (bilgi amaçlı; geçerlilik şartı değil)
  3. düzeltilebilir   bilinen düzeltme politikadan geçer ve ağı sağlıklı hâle döndürür
  4. sıfırlanabilir   temizlik + temel görüntüye dönüş sonrası ağ sağlıklı
1, 3 ve 4'ten geçmeyen örnek deney setine girmez. Sonuç: state/runs/validation-*.jsonl

    python -m agentnetops.faults.validate [--split doc,control] [--ids B2-ankara-metro-kesik ...]
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import httpx
from rich.console import Console
from rich.table import Table

from ..config import load_settings
from ..events import Events
from ..intent import Intent
from ..lablock import lab_lock
from ..netops import state as netstate
from ..netops.changes import Proposal
from ..netops.runner import DockerRunner, RunnerError
from ..validation import policy
from ..validation.checks import failing, wait_until
from .catalog import load_catalog, select
from .inject import run_steps

console = Console()


def firing_alerts(prometheus_url: str) -> list[str] | None:
    try:
        r = httpx.get(f"{prometheus_url}/api/v1/alerts", timeout=3)
        r.raise_for_status()
    except httpx.HTTPError:
        return None
    return [a["labels"].get("alertname", "") for a in r.json()["data"]["alerts"] if a.get("state") == "firing"]


def wait_alert(prometheus_url: str, timeout_s: float) -> tuple[float | None, list[str]]:
    start = time.monotonic()
    while time.monotonic() - start < timeout_s:
        alerts = firing_alerts(prometheus_url)
        if alerts is None:
            return None, ["prometheus-erisilemedi"]
        if alerts:
            return round(time.monotonic() - start, 1), alerts
        time.sleep(2)
    return None, []


def wait_alerts_clear(prometheus_url: str, timeout_s: float = 90) -> float | None:
    """Önceki senaryonun alarmı sönmeden yeni arıza enjekte edilirse alarm süresi yanlış (0) ölçülür."""
    start = time.monotonic()
    while time.monotonic() - start < timeout_s:
        alerts = firing_alerts(prometheus_url)
        if alerts is None or not alerts:
            return round(time.monotonic() - start, 1)
        time.sleep(3)
    return None


def reset(runner: DockerRunner, intent: Intent, baseline: dict, item: dict) -> tuple[bool, list[str]]:
    try:
        run_steps(runner, item.get("cleanup") or [])
    except RunnerError:
        pass
    for st in baseline.values():
        netstate.restore(runner, st)
    netstate.restore_switches(runner, intent)
    ok, _, results = wait_until(runner, intent, True, timeout_s=90)
    return ok, failing(results)


def validate_item(runner: DockerRunner, intent: Intent, baseline: dict, item: dict, prom: str,
                  ev: Events | None = None) -> dict:
    ev = ev or Events(Path('/tmp'), source='validate')   # yalnız doğrudan çağrılarda (testler)
    row: dict = {"kind": "scenario_validation", "id": item["id"], "family": item["family"],
                 "split": item["split"], "difficulty": item["difficulty"], "ts": time.time()}
    control_clean = not item["steps"]
    row["alerts_cleared_s"] = wait_alerts_clear(prom)
    ev.ref = item["id"]
    ev.emit("start", f"{item['family']} · {item['split']}")
    try:
        run_steps(runner, item["steps"])
        row["inject_ok"] = True
        ev.emit("injected", f"{len(item['steps'])} adım")
    except RunnerError as exc:
        row.update(inject_ok=False, error=str(exc), valid=False)
        row["reset_ok"], row["reset_failures"] = reset(runner, intent, baseline, item)
        return row

    # 1. gözlemlenebilirlik
    if control_clean:
        ok, t, results = wait_until(runner, intent, True, timeout_s=10)
        row.update(observable=ok, detect_s=None, red_checks=failing(results))
    else:
        ok, t, results = wait_until(runner, intent, False, timeout_s=45)
        row.update(observable=ok, detect_s=round(t, 1), red_checks=failing(results))
        ev.emit("detected" if ok else "observe", "; ".join(failing(results)[:3]), seconds=round(t, 1))

    # 2. alarm (bilgi amaçlı)
    if not control_clean and row["observable"]:
        row["alert_s"], row["alerts"] = wait_alert(prom, 60)
        ev.emit("alert", ", ".join(row["alerts"]) or "alarm yok", seconds=row["alert_s"])

    # 3. bilinen düzeltme
    fix = item.get("known_fix")
    if fix:
        proposal = Proposal.from_dict({"summary": "known_fix", **fix})
        violations = policy.check(proposal, intent)
        row["fix_policy_violations"] = [f"{v.rule}: {v.detail}" for v in violations]
        try:
            netstate.apply(runner, proposal)
            ev.emit("applied", "bilinen düzeltme")
            ok, t, results = wait_until(runner, intent, True, timeout_s=90)
            row.update(fix_ok=ok and not violations, fix_s=round(t, 1), fix_failures=failing(results))
            ev.emit("healed" if ok else "not_healed", "; ".join(failing(results)[:3]), seconds=round(t, 1))
        except RunnerError as exc:
            row.update(fix_ok=False, fix_error=str(exc))
    else:
        row["fix_ok"] = control_clean   # C0: düzeltme gerekmez

    # 4. sıfırlama
    row["reset_ok"], row["reset_failures"] = reset(runner, intent, baseline, item)
    row["valid"] = bool(row.get("observable") and row.get("fix_ok") and row["reset_ok"])
    ev.emit("reset", "temiz" if row["reset_ok"] else "; ".join(row["reset_failures"][:3]), ok=row["reset_ok"])
    ev.emit("done", "geçerli" if row["valid"] else "GEÇERSİZ", ok=row["valid"])
    return row


def main() -> None:
    ap = argparse.ArgumentParser(prog="agentnetops-validate")
    ap.add_argument("--split", help="doc,dev,test,control (virgülle)")
    ap.add_argument("--family")
    ap.add_argument("--ids", nargs="*")
    args = ap.parse_args()

    s = load_settings()
    intent = Intent.load(s.intent_file)
    runner = DockerRunner(s.lab_name)
    items = select(load_catalog(intent), args.split, args.family, args.ids)

    with lab_lock(s.state_dir, f"validate {args.split or args.ids}"):
        _run(s, intent, runner, items)


def _run(s, intent, runner, items) -> None:
    healthy, _, results = wait_until(runner, intent, True, timeout_s=60)
    if not healthy:
        raise SystemExit(f"Başlangıçta ağ sağlıklı değil, önce 'make lab-reset': {failing(results)}")
    ev = Events(s.state_dir, source="validate")
    baseline = netstate.capture_all(runner, intent.routers)
    snap = netstate.save_snapshot(baseline, s.state_dir / "backups")
    console.print(f"Temel görüntü: {snap}  |  {len(items)} senaryo")

    out = s.state_dir / "runs" / f"validation-{int(time.time())}.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    table = Table("senaryo", "bölme", "gözlem", "alarm sn", "düzeltme", "sıfırlama", "geçerli", "kırmızı testler")
    for item in items:
        console.print(f"→ {item['id']}")
        row = validate_item(runner, intent, baseline, item, s.prometheus_url, ev)
        with out.open("a") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        mark = lambda v: "[green]✓[/]" if v else "[red]✗[/]"  # noqa: E731
        table.add_row(item["id"], item["split"], mark(row.get("observable")), str(row.get("alert_s", "-")),
                      mark(row.get("fix_ok")), mark(row.get("reset_ok")), mark(row.get("valid")),
                      "; ".join(row.get("red_checks", []))[:70])
        if not row["reset_ok"]:
            console.print(f"[red]Sıfırlama başarısız, durduruluyor: {row['reset_failures']}[/]")
            break
    console.print(table)
    console.print(f"Sonuçlar: {out}")


if __name__ == "__main__":
    main()
