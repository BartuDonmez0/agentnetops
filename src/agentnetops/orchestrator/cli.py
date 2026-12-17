"""Komut satırı.

    agentnetops listen            # webhook alıcısı (arka planda, tmux/systemd)
    agentnetops watch             # yeni olayları sırayla işler, onayı burada ister
    agentnetops run --alert-file a.json [--no-barriers] [--single] [--auto-approve]
    agentnetops check             # ağın intent'e uygunluğunu raporlar
    agentnetops olay liste | goster N | ustlen N | coz N | kapat N | yeniden-ac N | rapor N | metrik
    agentnetops degisiklik liste | goster N | onayla N | reddet N [--not ...]   # dört göz onayı
    agentnetops degisiklik anahtar      # web onayı için kişisel anahtar (yalnız bir kez gösterilir)
    agentnetops denetim dogrula         # hash zincirli denetim kayıtlarının bütünlüğü
    agentnetops butce                   # LLM harcaması ve kalan bütçe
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
from ..netops import chain
from ..netops.changes import Proposal
from ..netops.runner import DockerRunner
from ..validation.checks import run_checks, wait_until
from . import change_control, incidents, pipeline, webhook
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
    deg = sub.add_parser("degisiklik", help="değişiklik kayıtları ve dört göz onayı")
    deg.add_argument("islem", nargs="?", default="liste", choices=["liste", "goster", "onayla", "reddet", "anahtar"])
    deg.add_argument("id", nargs="?", type=int)
    deg.add_argument("--not", dest="note", default="")
    sub.add_parser("butce", help="LLM harcaması ve kalan bütçe")
    den = sub.add_parser("denetim", help="denetim kayıtları")
    den.add_argument("islem", choices=["dogrula"])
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
    elif args.cmd == "degisiklik":
        _degisiklik(args, store, s.state_dir)
    elif args.cmd == "butce":
        import os

        from .. import budget
        t = budget.totals(s.state_dir)
        lim = os.environ.get("LLM_BUDGET_USD") or "tanımsız"
        price = "tanımlı" if budget.cost(1, 1) is not None else "tanımsız (LLM_PRICE_IN/OUT): yalnız token sayılıyor"
        console.print(f"Model: {s.llm_model} · fiyat: {price}")
        console.print(f"{t['calls']} çağrı · {t['prompt']:,} girdi + {t['completion']:,} çıktı token · "
                      f"{t['usd']:.4f} USD / bütçe {lim}")
        table = Table("kaynak", "çağrı", "token", "USD")
        for k, b in sorted(t["by_source"].items()):
            table.add_row(k, str(b["calls"]), f"{b['tokens']:,}", f"{b['usd']:.4f}")
        console.print(table)
    elif args.cmd == "denetim":
        bad = False
        for f in sorted((s.state_dir / "audit").glob("*.jsonl")):
            r = chain.verify(f)
            bad |= not r["ok"]
            mark = "[green]✓[/]" if r["ok"] else f"[red]✗ satır {r['broken_at']}: {r['reason']}[/]"
            console.print(f"{mark} {f.name}: {r['chained']} zincirli kayıt, {r['legacy']} zincir öncesi kayıt")
        raise SystemExit(1 if bad else 0)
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
            approver = change_approver(store, s.state_dir, row["id"])
            try:
                o = asyncio.run(pipeline.handle(alert, s, approver))
            except Exception as exc:  # olay kaybolmasın
                store.update(row["id"], status="failed", result=str(exc))
                store.log(row["id"], "otomasyon", "agentnetops", f"hata: {exc}")
                console.print_exception()
                continue
            store.update(row["id"], status=o.status, diagnosis=o.diagnosis, proposal=o.proposal,
                         validation=o.attempts, timings=o.timings, usage=o.usage, result=o.backup or "")
            store.log(row["id"], "otomasyon", "agentnetops", f"sonuç: {o.status}")
            if approver.cid and o.status in DONE:
                change_control.finish(store, s.state_dir, approver.cid, DONE[o.status])
            _print_outcome(o)


DONE = {"applied": "uygulandi", "rolled_back": "geri_alindi", "apply_failed_rolled_back": "basarisiz",
        "approval_context_changed": "basarisiz"}


def change_approver(store: Store, state_dir, incident_id: int):
    """Onay geri çağırması: değişiklik kaydı açar, dört göz kararını bekler (CLI ya da web konsolu)."""
    def approve(diagnosis: dict, proposal: Proposal, validation: dict) -> bool:
        approve.cid = change_control.create(store, state_dir, incident_id, proposal.to_dict(), validation)
        console.print(Panel(Syntax(proposal.render_diff(), "diff"),
                            title=f"Değişiklik #{approve.cid}: {proposal.summary}"))
        console.print(f"Dört göz onayı bekleniyor: [bold]agentnetops degisiklik onayla {approve.cid}[/] "
                      "(iki farklı onaycı) ya da web konsolu")
        state = change_control.wait_decision(store, state_dir, approve.cid)
        console.print(f"Değişiklik #{approve.cid}: {change_control.LABEL[state]}")
        return state == "onaylandi"
    approve.cid = None
    return approve


def _degisiklik(args, store: Store, state_dir) -> None:
    if args.islem == "liste":
        table = Table("id", "olay", "durum", "isteyen", "açılış", "özet", "onaylar")
        for row in store.db.execute("SELECT * FROM changes ORDER BY id DESC LIMIT 30"):
            votes = json.loads(row["approvals"])
            table.add_row(str(row["id"]), str(row["incident_id"] or "-"), change_control.LABEL[row["state"]],
                          row["requested_by"], time.strftime("%d.%m %H:%M", time.localtime(row["created"])),
                          json.loads(row["proposal"]).get("summary", "")[:50],
                          ", ".join(f"{v['user']} {'✓' if v['approve'] else '✗'}" for v in votes) or "-")
        console.print(table)
        return
    if args.islem == "anahtar":   # web konsolunda onay için kişisel anahtar; özet dosyaya, anahtar yalnız ekrana
        import hashlib
        import secrets

        import yaml
        user = getpass.getuser()
        f = state_dir / "onaycilar.yaml"
        data = yaml.safe_load(f.read_text()) if f.exists() else {}
        if user not in (data.get("users") or {}):
            raise SystemExit(f"{user} onaycı değil: önce {f} dosyasına eklenmeli")
        token = secrets.token_urlsafe(18)
        data["users"][user]["token_sha256"] = hashlib.sha256(token.encode()).hexdigest()
        f.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False))
        console.print(f"Web onay anahtarınız (yalnız bir kez gösterilir, saklanmaz): [bold]{token}[/]")
        return
    if args.id is None or change_control.get(store, args.id) is None:
        raise SystemExit("değişiklik numarası gerekli (agentnetops degisiklik liste)")
    if args.islem == "goster":
        row = change_control.get(store, args.id)
        p = Proposal.from_dict(json.loads(row["proposal"]))
        console.print(Panel(Syntax(p.render_diff(), "diff"), title=f"#{args.id} {change_control.LABEL[row['state']]}"))
        console.print(Panel(json.dumps(json.loads(row["validation"] or "{}"), ensure_ascii=False, indent=2)[:3000],
                            title="Doğrulama (politika + dijital ikiz)"))
        console.print_json(row["approvals"])
        return
    try:
        state = change_control.decide(store, state_dir, args.id, getpass.getuser(), args.islem == "onayla", args.note)
    except change_control.ApprovalError as exc:
        raise SystemExit(str(exc)) from None
    console.print(f"#{args.id} → {change_control.LABEL[state]}")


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
