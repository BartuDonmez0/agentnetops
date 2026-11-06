"""Komut satırı.

    agentnetops listen            # webhook alıcısı (arka planda, tmux/systemd)
    agentnetops watch             # yeni olayları sırayla işler, onayı burada ister
    agentnetops run --alert-file a.json [--no-barriers] [--single] [--auto-approve]
    agentnetops check             # ağın intent'e uygunluğunu raporlar
    agentnetops olay liste | goster N | ustlen N | coz N | kapat N | yeniden-ac N | rapor N | metrik
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import json
import time
from dataclasses import asdict

from rich.console import Console
from rich.panel import Panel
from rich.prompt import Confirm
from rich.syntax import Syntax
from rich.table import Table

from ..config import load_settings
from ..intent import Intent
from ..netops.changes import Proposal
from ..netops.runner import DockerRunner
from ..validation.checks import run_checks, wait_until
from . import incidents, pipeline, webhook
from .store import Store

console = Console()


def human_approve(diagnosis: dict, proposal: Proposal, validation: dict) -> bool:
    console.print(Panel(json.dumps(diagnosis, ensure_ascii=False, indent=2), title="Teşhis"))
    console.print(Panel(Syntax(proposal.render_diff(), "diff"), title=f"Öneri: {proposal.summary}"))
    console.print(Panel(json.dumps(validation, ensure_ascii=False, indent=2)[:3000], title="Doğrulama"))
    return Confirm.ask("Bu değişiklik canlı ağa uygulansın mı?", default=False)


def _print_outcome(o: pipeline.Outcome) -> None:
    color = {"applied": "green", "rolled_back": "yellow"}.get(o.status, "red")
    console.print(f"[bold {color}]Sonuç: {o.status}[/]  süreler: {o.timings}  token: {o.usage}")


def main() -> None:
    ap = argparse.ArgumentParser(prog="agentnetops")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("listen")
    sub.add_parser("watch")
    chk = sub.add_parser("check")
    chk.add_argument("--wait", type=int, default=0, help="sağlıklı olana kadar en fazla N sn bekle")
    olay = sub.add_parser("olay", aliases=["incidents"], help="olay kayıtları (ITIL olay yönetimi)")
    olay.add_argument("islem", nargs="?", default="liste",
                      choices=["liste", "goster", "ustlen", "coz", "kapat", "yeniden-ac", "rapor", "metrik"])
    olay.add_argument("id", nargs="?", type=int)
    olay.add_argument("--not", dest="note", default="", help="zaman çizelgesine düşülecek not")
    olay.add_argument("--kim", default=getpass.getuser(), help="işlemi yapan (varsayılan: oturum kullanıcısı)")
    run = sub.add_parser("run")
    run.add_argument("--alert-file", required=True)
    run.add_argument("--no-barriers", action="store_true", help="YALNIZ deney: politika ve ikiz atlanır")
    run.add_argument("--single", action="store_true", help="tek ajan mimarisi")
    run.add_argument("--auto-approve", action="store_true", help="YALNIZ deney: onay otomatik verilir")
    args = ap.parse_args()

    s = load_settings()
    store = Store(s.state_dir / "incidents" / "incidents.db")

    if args.cmd == "listen":
        console.print("Webhook dinleniyor: http://127.0.0.1:9500/alert")
        webhook.serve(store, Intent.load(s.intent_file).raw["incident"])
    elif args.cmd == "check":
        runner, intent = DockerRunner(s.lab_name), Intent.load(s.intent_file)
        if args.wait:
            _, _, results = wait_until(runner, intent, True, timeout_s=args.wait)
        else:
            results = run_checks(runner, intent)
        table = Table("test", "durum", "ayrıntı")
        for r in results:
            table.add_row(r.name, "[green]✓[/]" if r.ok else "[red]✗[/]", r.detail)
        console.print(table)
        raise SystemExit(0 if all(r.ok for r in results) else 1)
    elif args.cmd in ("olay", "incidents"):
        _olay(args, store, Intent.load(s.intent_file).raw["incident"])
    elif args.cmd == "run":
        alert = json.loads(open(args.alert_file).read())
        approve = (lambda *_: True) if args.auto_approve else human_approve
        o = asyncio.run(pipeline.handle(alert, s, approve, barriers=not args.no_barriers,
                                        architecture="single" if args.single else "multi"))
        _print_outcome(o)
        console.print_json(json.dumps(asdict(o), ensure_ascii=False, default=str))
    elif args.cmd == "watch":
        console.print("Yeni olaylar bekleniyor (Ctrl+C ile çık)")
        while True:
            row = store.next_new()
            if row is None:
                time.sleep(2)
                continue
            store.update(row["id"], status="running")
            store.log(row["id"], "otomasyon", "agentnetops", "teşhis başladı (salt okunur ajanlar)")
            alert = json.loads(row["alert"])
            console.rule(f"Olay #{row['id']}: {alert.get('annotations', {}).get('summary', '')}")
            try:
                o = asyncio.run(pipeline.handle(alert, s, human_approve))
            except Exception as exc:  # olay kaybolmasın
                store.update(row["id"], status="failed", result=str(exc))
                store.log(row["id"], "otomasyon", "agentnetops", f"hata: {exc}")
                console.print_exception()
                continue
            store.update(row["id"], status=o.status, diagnosis=o.diagnosis, proposal=o.proposal,
                         validation=o.attempts, timings=o.timings, usage=o.usage, result=o.backup or "")
            store.log(row["id"], "otomasyon", "agentnetops", f"sonuç: {o.status}")
            _print_outcome(o)


def _olay(args, store: Store, policy: dict) -> None:
    color = {"P1": "red", "P2": "yellow", "P3": "cyan", "P4": "white"}
    if args.islem == "liste":
        table = Table("id", "öncelik", "durum", "sahibi", "açılış", "servis", "alarm", "SLA")
        for row in store.recent(30):
            alert = json.loads(row["alert"])
            s = incidents.sla(row, policy)
            breach = "-" if incidents.legacy(row) else "ihlal" if s["ack_breach"] or s["resolve_breach"] else "uygun"
            table.add_row(str(row["id"]), f"[{color.get(row['priority'], 'white')}]{row['priority']}[/]",
                          incidents.LABEL.get(row["state"], row["state"]), row["owner"] or "-",
                          time.strftime("%d.%m %H:%M", time.localtime(row["created"])), row["service"] or "-",
                          alert.get("annotations", {}).get("summary", "")[:60], breach)
        console.print(table)
        return
    if args.islem == "metrik":
        table = Table("öncelik", "toplam", "açık", "MTTA (dk)", "MTTR (dk)", "SLA ihlali", "hedef (ack/çözüm)")
        for p, m in incidents.metrics(store, policy).items():
            t = policy["targets"][p]
            table.add_row(p, str(m["toplam"]), str(m["acik"]), str(m["mtta_dk"] or "-"), str(m["mttr_dk"] or "-"),
                          str(m["sla_ihlali"]), f"{t['ack_min']} / {t['resolve_min']} dk")
        console.print(table)
        return
    if args.id is None or store.get(args.id) is None:
        raise SystemExit("olay numarası gerekli (agentnetops olay liste)")
    if args.islem == "goster":
        row = store.get(args.id)
        console.print(Panel(json.dumps(incidents.sla(row, policy), ensure_ascii=False), title=f"#{args.id} SLA"))
        table = Table("zaman", "olay", "kim", "not")
        for e in store.timeline(args.id):
            table.add_row(time.strftime("%d.%m %H:%M:%S", time.localtime(e["ts"])), e["kind"], e["actor"], e["note"])
        console.print(table)
    elif args.islem == "rapor":
        print(incidents.postmortem(store, args.id, policy))
    else:
        try:
            state = incidents.transition(store, args.id, args.islem, args.kim, args.note)
        except incidents.TransitionError as exc:
            raise SystemExit(str(exc)) from None
        console.print(f"#{args.id} → {incidents.LABEL[state]}")


if __name__ == "__main__":
    main()
