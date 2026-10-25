"""Etkileşimli simülasyon: bir arızayı enjekte et, ağın ve panoların tepkisini izle, düzelt, sıfırla.
Demo ve eğitim içindir; her adım olay akışına yazılır (canlı topoloji sayfası ve Grafana zaman çizelgesi).

    agentnetops-sim list [--split doc]
    agentnetops-sim run S3-ospf-area-mismatch                 # enjekte + izle + sıfırla (düzeltme yok)
    agentnetops-sim run S3-ospf-area-mismatch --fix known     # bilinen düzeltme, politika kontrolüyle
    agentnetops-sim run S3-ospf-area-mismatch --fix known --twin --hold 30
"""

from __future__ import annotations

import argparse
import time

from rich.console import Console
from rich.table import Table

from .config import load_settings
from .events import Events
from .faults.catalog import load_catalog, select
from .faults.inject import run_steps
from .intent import Intent
from .lablock import LabBusy, lab_lock
from .netops import state as netstate
from .netops.changes import Proposal
from .netops.runner import DockerRunner, RunnerError
from .validation import policy, twin
from .validation.checks import failing, run_checks, wait_stable_healthy, wait_until

console = Console()


def _show(results, title: str) -> None:
    t = Table(title=title, show_lines=False)
    t.add_column("test")
    t.add_column("durum")
    t.add_column("ayrıntı")
    for r in results:
        if not r.ok:
            t.add_row(r.name, "[red]✗[/]", r.detail)
    ok = sum(r.ok for r in results)
    t.caption = f"{ok}/{len(results)} test geçiyor"
    console.print(t)


def _reset(runner, intent, baseline, scenario, ev) -> bool:
    try:
        run_steps(runner, scenario.get("cleanup") or [])
    except RunnerError:
        pass
    for st in baseline.values():
        netstate.restore(runner, st)
    ok, _, res = wait_until(runner, intent, True, timeout_s=90)
    ev.emit("reset", "temiz" if ok else "; ".join(failing(res)[:3]), ok=ok)
    ev.emit("done")
    console.print("[green]Ağ temel hâline döndü.[/]" if ok else f"[red]Sıfırlama eksik:[/] {failing(res)}")
    return ok


def run(scenario: dict, fix: str, use_twin: bool, hold_s: int) -> int:
    s = load_settings()
    intent = Intent.load(s.intent_file)
    runner = DockerRunner(s.lab_name)
    ev = Events(s.state_dir, source="sim", ref=scenario["id"])
    try:
        with lab_lock(s.state_dir, f"sim {scenario['id']}", timeout_s=30):
            ok, _, res = wait_until(runner, intent, True, timeout_s=60)
            if not ok:
                console.print(f"[red]Ağ başlangıçta sağlıklı değil; önce `make lab-reset`.[/] {failing(res)}")
                return 1
            baseline = netstate.capture_all(runner, intent.routers)
            ev.emit("start", f"{scenario['family']} · {scenario['difficulty']}")
            console.rule(f"[bold]{scenario['id']}[/] — {scenario['family']}")
            try:
                run_steps(runner, scenario["steps"])
                steps = [" ".join(map(str, st.get("netns") or st.get("frr") or [st.get("vtysh", "")]))
                         for st in scenario["steps"]]
                ev.emit("injected", "; ".join(steps)[:250])
                console.print("[yellow]Arıza enjekte edildi.[/] Canlı topoloji: http://localhost:9343")
                if scenario["steps"]:
                    broke, t, res = wait_until(runner, intent, False, timeout_s=45)
                    ev.emit("detected" if broke else "observe",
                            "; ".join(failing(res)[:3]) if broke else "45 sn içinde hiçbir test bozulmadı",
                            seconds=round(t, 1))
                    _show(res, f"Arıza {t:.0f} sn sonra" if broke else "Arıza gözlemlenemedi")
                if hold_s:
                    console.print(f"{hold_s} sn izleme süresi (panolara bak)…")
                    ev.emit("observe", f"{hold_s} sn izleme")
                    time.sleep(hold_s)
                    _show(run_checks(runner, intent), "İzleme sonu")

                if fix == "known" and scenario.get("known_fix"):
                    proposal = Proposal.from_dict({"summary": "bilinen düzeltme", **scenario["known_fix"]})
                    console.print("[cyan]Öneri:[/]\n" + proposal.render_diff())
                    violations = policy.check(proposal, intent)
                    ev.emit("policy", "geçti" if not violations else "; ".join(x.detail for x in violations)[:250],
                            ok=not violations)
                    if violations:
                        console.print(f"[red]Politika reddetti:[/] {[x.detail for x in violations]}")
                    else:
                        if use_twin:
                            console.print("Dijital ikizde deneniyor (~1–2 dk)…")
                            rep = twin.validate(proposal, intent, s.topology_file,
                                                netstate.capture_all(runner, intent.routers))
                            ev.emit("twin", "geçti" if rep.ok else "; ".join(rep.failures())[:250], ok=rep.ok,
                                    seconds=round(rep.duration_s, 1))
                            console.print(f"İkiz: {'[green]geçti[/]' if rep.ok else '[red]reddetti[/]'} "
                                          f"({rep.duration_s:.0f} sn)")
                            if not rep.ok:
                                raise RuntimeError("ikiz reddetti, canlıya uygulanmadı")
                        netstate.apply(runner, proposal)
                        ev.emit("applied", proposal.summary)
                        healed, res = wait_stable_healthy(runner, intent, timeout_s=90)
                        ev.emit("healed" if healed else "not_healed", "; ".join(failing(res)[:3]))
                        _show(res, "[green]Ağ iyileşti[/]" if healed else "[red]Ağ iyileşmedi[/]")
            except (RunnerError, RuntimeError) as exc:
                ev.emit("error", str(exc))
                console.print(f"[red]{exc}[/]")
            finally:
                # Beklenmeyen bir hata olsa bile ağ temel hâline döndürülür; hata yine yukarı iletilir
                ok = _reset(runner, intent, baseline, scenario, ev)
            return 0 if ok else 2
    except LabBusy as exc:
        console.print(f"[red]{exc}[/]")
        return 3


def main() -> None:
    ap = argparse.ArgumentParser(prog="agentnetops-sim")
    sub = ap.add_subparsers(dest="cmd", required=True)
    ls = sub.add_parser("list")
    ls.add_argument("--split", default="doc,control")
    r = sub.add_parser("run")
    r.add_argument("scenario")
    r.add_argument("--fix", choices=["none", "known"], default="none")
    r.add_argument("--twin", action="store_true", help="düzeltmeyi önce dijital ikizde dene")
    r.add_argument("--hold", type=int, default=15, help="arızadan sonra izleme süresi (sn)")
    args = ap.parse_args()
    s = load_settings()
    catalog = load_catalog(Intent.load(s.intent_file))
    if args.cmd == "list":
        for it in select(catalog, args.split):
            console.print(f"{it['id']:40} {it['difficulty']:8} {it['family']}")
        return
    found = select(catalog, ids=[args.scenario])
    if not found:
        raise SystemExit(f"bilinmeyen senaryo: {args.scenario}")
    raise SystemExit(run(found[0], args.fix, args.twin, args.hold))


if __name__ == "__main__":
    main()
