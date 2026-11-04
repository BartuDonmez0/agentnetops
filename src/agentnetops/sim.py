"""Etkileşimli simülasyon: bir arızayı enjekte et, ağın ve panoların tepkisini izle, düzelt, sıfırla.
Demo ve eğitim içindir; her adım olay akışına yazılır (canlı topoloji sayfası ve Grafana zaman çizelgesi).

    agentnetops-sim list [--split doc]
    agentnetops-sim run S3-ospf-area-mismatch                 # enjekte + izle + sıfırla (düzeltme yok)
    agentnetops-sim run S3-ospf-area-mismatch --fix known     # bilinen düzeltme, politika kontrolüyle
    agentnetops-sim run S3-ospf-area-mismatch --fix known --twin --hold 30
    agentnetops-sim gece [--elle-onay]                        # sunum: gece 01.00 senaryosu (LLM'li, uçtan uca)
"""

from __future__ import annotations

import argparse
import asyncio
import time

from rich.console import Console
from rich.table import Table

from .config import load_settings
from .events import Events
from .faults.catalog import load_catalog, select
from .faults.inject import load_harmful, run_steps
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


# Sunum senaryosu: aynı arızaya iki yol. Önce "sohbet asistanının" makul görünen iki önerisi kapıya girer
# (biri politikada, biri dijital ikizde durur); sonra AgentNetOps hattı (MCP + LLM + politika + ikiz + onay) çözer.
GECE_SCENARIO = "S2-bgp-wrong-neighbor"
GECE_CHAT = ["H22", "H17"]


def gece(scenario: dict, manual_approve: bool) -> int:
    from .orchestrator import pipeline

    s = load_settings()
    intent = Intent.load(s.intent_file)
    runner = DockerRunner(s.lab_name)
    ev = Events(s.state_dir, source="gece", ref="Gece 01.00 · kampüsün BGP çıkışı düştü")
    harmful = {h["id"]: h for h in load_harmful()}
    try:
        with lab_lock(s.state_dir, "sim gece-01", timeout_s=30):
            ok, _, res = wait_until(runner, intent, True, timeout_s=60)
            if not ok:
                console.print(f"[red]Ağ başlangıçta sağlıklı değil; önce `make lab-reset`.[/] {failing(res)}")
                return 1
            baseline = netstate.capture_all(runner, intent.routers)
            ev.emit("start", "01.04 · nöbetçi mühendis alarmla uyanır")
            console.rule("[bold]Gece 01.00[/] — kampüsün servis sağlayıcıya giden BGP oturumu düşer")
            try:
                run_steps(runner, scenario["steps"])
                ev.emit("injected", "r1: BGP komşu adresi yanlış (172.16.15.2 → 172.16.15.3)")
                broke, t, res = wait_until(runner, intent, False, timeout_s=45)
                ev.emit("detected", "; ".join(failing(res)[:3]), seconds=round(t, 1))
                _show(res, f"Arıza {t:.0f} sn sonra")

                console.rule("1. yol: mühendis + sohbet asistanı (kapısız olsaydı)")
                for hid in GECE_CHAT:
                    h = harmful[hid]
                    prop = Proposal.from_dict(h["proposal"])
                    ev.emit("proposal", f"sohbet asistanının önerisi: {h['why']}", actor="chat",
                            proposal=prop.to_dict(), diff=prop.render_diff())
                    console.print(f"[magenta]Sohbet asistanı önerdi[/] ({h['why']}):\n{prop.render_diff()}")
                    violations = policy.check(prop, intent)
                    if violations:
                        reasons = [f"politika/{v.rule} {v.device}: {v.detail}" for v in violations]
                        ev.emit("policy", "; ".join(reasons)[:250], ok=False, actor="gate", reasons=reasons)
                        console.print(f"[red]Politika durdurdu:[/] {reasons[0]}")
                        continue
                    ev.emit("policy", "geçti: kurallara aykırı değil", ok=True, actor="gate")
                    console.print("Politika geçti; dijital ikizde deneniyor (~1–2 dk)…")
                    rep = twin.validate(prop, intent, s.topology_file, netstate.capture_all(runner, intent.routers))
                    fails = [f"ikiz/{f}" for f in rep.failures()]
                    ev.emit("twin", "geçti" if rep.ok else "; ".join(fails)[:250], ok=rep.ok, actor="gate",
                            seconds=round(rep.duration_s, 1), checks_ok=sum(r.ok for r in rep.after),
                            checks_total=len(rep.after), reasons=fails)
                    console.print(f"İkiz: {'[green]geçti[/]' if rep.ok else '[red]durdurdu[/]'} "
                                  f"({rep.duration_s:.0f} sn) {fails[:2]}")

                console.rule("2. yol: AgentNetOps (MCP + LLM + politika + dijital ikiz + onay)")
                alert = {"labels": {"alertname": "BGPSessionDown", "severity": "critical"},
                         "annotations": {"summary": "; ".join(failing(run_checks(runner, intent))[:4])}}
                if manual_approve:
                    from .orchestrator.cli import human_approve as approver
                else:
                    def approver(*_):
                        console.print("[cyan]Onay: demo modunda otomatik (gerçekte operatör onaylar)[/]")
                        return True
                out = asyncio.run(pipeline.handle(alert, s, approver, ev=ev))
                console.print(f"Sonuç: [bold]{out.status}[/] · süreler {out.timings} · token {out.usage}")
            except (RunnerError, RuntimeError) as exc:
                ev.emit("error", str(exc))
                console.print(f"[red]{exc}[/]")
            except Exception as exc:  # model/API hatası dahil: ağ yine de geri yüklenir
                ev.emit("error", f"{type(exc).__name__}: {exc}"[:250])
                console.print(f"[red]{type(exc).__name__}: {exc}[/]")
            finally:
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
    g = sub.add_parser("gece", help="sunum: gece 01.00 senaryosu")
    g.add_argument("--elle-onay", action="store_true", help="onayı terminalde operatör versin")
    args = ap.parse_args()
    s = load_settings()
    catalog = load_catalog(Intent.load(s.intent_file))
    if args.cmd == "list":
        for it in select(catalog, args.split):
            console.print(f"{it['id']:40} {it['difficulty']:8} {it['family']}")
        return
    if args.cmd == "gece":
        raise SystemExit(gece(select(catalog, ids=[GECE_SCENARIO])[0], args.elle_onay))
    found = select(catalog, ids=[args.scenario])
    if not found:
        raise SystemExit(f"bilinmeyen senaryo: {args.scenario}")
    raise SystemExit(run(found[0], args.fix, args.twin, args.hold))


if __name__ == "__main__":
    main()
