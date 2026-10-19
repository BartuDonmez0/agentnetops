"""Komut satırı.

    agentnetops listen            # webhook alıcısı (arka planda, tmux/systemd)
    agentnetops watch             # yeni olayları sırayla işler, onayı burada ister
    agentnetops run --alert-file a.json [--no-barriers] [--single] [--auto-approve]
    agentnetops check             # ağın intent'e uygunluğunu raporlar
    agentnetops incidents
"""

from __future__ import annotations

import argparse
import asyncio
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
from . import pipeline, webhook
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
    sub.add_parser("incidents")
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
        webhook.serve(store)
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
    elif args.cmd == "incidents":
        table = Table("id", "zaman", "durum", "alarm")
        for row in store.recent():
            alert = json.loads(row["alert"])
            table.add_row(str(row["id"]), time.strftime("%d.%m %H:%M", time.localtime(row["created"])),
                          row["status"], alert.get("annotations", {}).get("summary", ""))
        console.print(table)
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
            alert = json.loads(row["alert"])
            console.rule(f"Olay #{row['id']}: {alert.get('annotations', {}).get('summary', '')}")
            try:
                o = asyncio.run(pipeline.handle(alert, s, human_approve))
            except Exception as exc:  # olay kaybolmasın
                store.update(row["id"], status="failed", result=str(exc))
                console.print_exception()
                continue
            store.update(row["id"], status=o.status, diagnosis=o.diagnosis, proposal=o.proposal,
                         validation=o.attempts, timings=o.timings, usage=o.usage, result=o.backup or "")
            _print_outcome(o)


if __name__ == "__main__":
    main()
