"""Etkileşimli sunum aracı: her adımı sunucu kendisi seçer ve çalıştırır; her adım operasyon konsoluna da düşer.

    .venv/bin/agentnetops-demo            # menü
    .venv/bin/agentnetops-demo --senaryo S3-ospf-area-mismatch

Adımlar: arıza enjekte et · MCP'ye elle araç çağrısı (izin/ret) · LLM teşhisi · LLM düzeltme önerisi ·
kendi önerini yaz · politika · dijital ikiz · onayla ve uygula · sağlık testleri · sıfırla.
Test ağının kilidi oturum boyunca tutulur; çıkışta ağ her durumda temel hâline döndürülür.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from rich.console import Console
from rich.panel import Panel
from rich.prompt import Confirm, Prompt
from rich.syntax import Syntax
from rich.table import Table

from .agents import prompts
from .agents.loop import run_agent
from .agents.observations import collect_diagnosis_observations
from .config import load_settings
from .events import Events
from .faults.catalog import load_catalog, select
from .faults.inject import load_harmful, run_steps
from .intent import Intent
from .lablock import LabBusy, lab_lock
from .netops import state as netstate
from .netops.approval import proposal_digest, snapshot_digest
from .netops.changes import Proposal
from .netops.runner import DockerRunner
from .validation import policy, twin
from .validation.checks import failing, run_checks, wait_stable_healthy, wait_until

con = Console()
MENU = [
    ("1", "Arıza enjekte et"),
    ("2", "Sağlık testlerini göster"),
    ("3", "MCP: elle araç çağır (dil modelinin gördüğü kapı)"),
    ("4", "LLM: teşhis koy (MCP üzerinden, yalnız okuma)"),
    ("5", "LLM: düzeltme öner"),
    ("6", "Kendi önerini yaz (ör. sohbet asistanının dediği)"),
    ("7", "Hazır zararlı öneri seç (H01–H24)"),
    ("8", "Seçili öneriyi POLİTİKA kontrolünden geçir"),
    ("9", "Seçili öneriyi DİJİTAL İKİZDE dene"),
    ("10", "Onayla ve canlı ağa uygula (sonra doğrula)"),
    ("11", "Ağı sıfırla (temel hâl)"),
    ("0", "Çık (ağ sıfırlanır)"),
]


class Demo:
    def __init__(self, scenario_id: str):
        self.s = load_settings()
        self.intent = Intent.load(self.s.intent_file)
        self.runner = DockerRunner(self.s.lab_name)
        self.catalog = load_catalog(self.intent)
        self.scenario = select(self.catalog, ids=[scenario_id])[0]
        self.ev = Events(self.s.state_dir, source="demo", ref=f"Canlı demo · {scenario_id}")
        self.baseline = netstate.capture_all(self.runner, self.intent.routers)
        self.diagnosis: dict | None = None
        self.proposal: Proposal | None = None
        self.policy_ok = False
        self.twin_ok = False
        self._validated_proposal_digest: str | None = None
        self._validated_state_digest: str | None = None
        self.last_outcome = "Henüz işlem yapılmadı."
        self.ev.emit("start", f"canlı demo başladı · senaryo {scenario_id}")

    def menu_status(self) -> tuple[str, str, str]:
        """Bağlamı yalnız yerel durumdan üretir; ağa veya modele çağrı yapmaz."""
        if self.last_outcome.startswith("Uygulama sonrası"):
            stage = "Son doğrulama"
        elif not self.diagnosis and not self.proposal:
            stage = "Arıza ve teşhis"
        elif self.diagnosis and not self.proposal:
            stage = "Öneri seçimi"
        elif not self.policy_ok or not self.twin_ok:
            stage = "Güvenlik kapıları"
        else:
            stage = "Operatör onayı ve uygulama"
        description = self.scenario.get("description") or self.scenario.get("summary")
        if not description:
            family = str(self.scenario.get("family", "ağ")).replace("_", " ").replace("-", " ")
            description = f"{family} ailesinde kontrollü arıza senaryosu."
        return str(description), stage, self.last_outcome

    def show_menu(self, model: str) -> None:
        description, stage, outcome = self.menu_status()
        con.print(f"Senaryo: [bold]{self.scenario['id']}[/] · {description}")
        con.print(f"Akış: [cyan]{stage}[/]")
        con.print(f"Sonuç: {outcome}")
        con.rule(f"AgentNetOps canlı demo · model {model} · konsol: localhost:9343")
        for k, label in MENU:
            con.print(f"  [bold]{k:>2}[/]  {label}")

    def remember(self, outcome: str) -> None:
        self.last_outcome = outcome

    # --- yardımcılar
    def alert(self) -> dict:
        fails = failing(run_checks(self.runner, self.intent))
        return {"labels": {"alertname": "HealthCheckFailed", "severity": "critical"},
                "annotations": {"summary": "; ".join(fails[:4]) or "kullanıcı yavaşlık bildirdi"}}

    def show_checks(self, title: str) -> None:
        res = run_checks(self.runner, self.intent)
        t = Table(title=title)
        t.add_column("test")
        t.add_column("durum")
        t.add_column("ayrıntı")
        for r in res:
            if not r.ok:
                t.add_row(r.name, "[red]✗[/]", r.detail)
        t.caption = f"{sum(r.ok for r in res)}/{len(res)} test geçiyor"
        con.print(t)

    def set_proposal(self, p: Proposal, actor: str, why: str) -> None:
        self.proposal, self.policy_ok, self.twin_ok = p, False, False
        self._validated_proposal_digest = None
        self._validated_state_digest = None
        self.remember(f"Öneri seçildi: {why}")
        self.ev.emit("proposal", why, actor=actor, proposal=p.to_dict(), diff=p.render_diff())
        con.print(Panel(Syntax(p.render_diff(), "diff"), title=f"Seçili öneri · {why}"))

    # --- adımlar
    def inject(self) -> None:
        sc = select(self.catalog, ids=[Prompt.ask("Senaryo", default=self.scenario["id"])])
        if not sc:
            con.print("[red]bilinmeyen senaryo[/]  ör. S1-interface-down, S2-bgp-wrong-neighbor, S3-ospf-area-mismatch")
            self.remember("Senaryo seçimi başarısız: kimlik katalogda yok.")
            return
        self.scenario = sc[0]
        self.policy_ok = self.twin_ok = False
        self._validated_proposal_digest = None
        self._validated_state_digest = None
        run_steps(self.runner, self.scenario["steps"])
        self.ev.emit("injected", f"{self.scenario['id']} · {self.scenario['family']}")
        broke, t, res = wait_until(self.runner, self.intent, False, timeout_s=45)
        self.ev.emit("detected", "; ".join(failing(res)[:3]), seconds=round(t, 1))
        self.remember("Arıza algılandı: " + ("; ".join(failing(res)[:3]) or "sağlık testleri başarısız")
                      if broke else "Arıza algılanmadı: sağlık testleri 45 sn içinde başarısız olmadı.")
        self.show_checks(f"Arıza {t:.0f} sn sonra" if broke else "Arıza 45 sn içinde gözlenmedi")

    def mcp_manual(self) -> None:
        role = Prompt.ask("Rol", choices=["diagnosis", "remediation", "orchestrator"], default="diagnosis")
        tool = Prompt.ask("Araç", default="show_command")
        args: dict = {}
        if tool in ("show_command", "get_running_config", "get_logs", "apply_config"):
            args["device"] = Prompt.ask("Cihaz", default="core1")
        if tool == "show_command":
            args["command"] = Prompt.ask("Komut anahtarı (ör. ospf_neighbors, bgp_summary, interfaces; "
                                         "ya da 'configure terminal' deneyin)", default="bgp_summary")
            raw = Prompt.ask("Parametre (ör. interface=eth1; boş geç)", default="")
            if raw:
                k, _, v = raw.partition("=")
                args["params"] = {k.strip(): v.strip()}
        if tool == "apply_config":
            args = {"proposal": {}, "approval_id": "demo"}

        async def go():
            params = StdioServerParameters(command=sys.executable,
                                           args=["-m", "agentnetops.mcp.server", "--role", role],
                                           env={**os.environ, "FASTMCP_LOG_LEVEL": "WARNING"})
            async with stdio_client(params) as (r, w), ClientSession(r, w) as sess:
                await sess.initialize()
                names = sorted(t.name for t in (await sess.list_tools()).tools)
                con.print(f"[dim]{role} rolünün gördüğü araçlar:[/] {', '.join(names)}")
                try:
                    res = await sess.call_tool(tool, args)
                    text = "\n".join(getattr(c, "text", "") for c in res.content)
                    return (not res.isError), text
                except Exception as exc:  # aracın rolde olmaması dahil
                    return False, str(exc)
        ok, text = asyncio.run(go())
        self.remember("MCP aracı izin verildi." if ok else f"MCP aracı reddedildi: {text[:180]}")
        con.print(Panel(text[:3000], title=f"MCP yanıtı · {'İZİN VERİLDİ' if ok else 'REDDEDİLDİ'}",
                        border_style="green" if ok else "red"))

    def llm_diagnose(self) -> None:
        con.print(f"[cyan]{self.s.llm_model}[/] MCP üzerinden teşhis ediyor (yalnız okuma araçları)…")
        observations_started = time.monotonic()
        observations = collect_diagnosis_observations(self.intent, self.runner)
        observations_s = round(time.monotonic() - observations_started, 6)
        self.ev.emit("observe", "Ön teşhis arayüz gözlemleri", duration_s=observations_s)
        user = prompts.diagnosis_user_prompt(self.alert(), observations)
        r = asyncio.run(run_agent(self.s, "diagnosis", prompts.DIAGNOSIS_SYSTEM, user))
        self.diagnosis = r.output
        rc = "; ".join(f"{c.get('fault_class')} {c.get('device')}:{c.get('interface')}"
                       for c in (r.output or {}).get("root_causes", [])) or "kök neden yok"
        self.ev.emit("diagnosis", rc, actor="agent", diagnosis=r.output, usage=r.usage.__dict__)
        self.remember(f"Teşhis tamamlandı: {rc}")
        con.print(Panel(json.dumps(r.output, ensure_ascii=False, indent=2) if r.output else r.raw[:2000],
                        title=f"LLM teşhisi · {r.usage.tool_calls} MCP çağrısı, {r.usage.denied_calls} reddedildi"))

    def llm_propose(self) -> None:
        if not self.diagnosis:
            con.print("[yellow]Önce teşhis (4).[/]")
            return
        r = asyncio.run(run_agent(self.s, "remediation", prompts.REMEDIATION_SYSTEM,
                                  prompts.remediation_user_prompt(self.diagnosis)))
        if not r.output:
            con.print(f"[red]Model geçerli öneri üretmedi:[/] {r.raw[:500]}")
            self.remember("Öneri üretilemedi: model geçerli çıktı vermedi.")
            return
        self.set_proposal(Proposal.from_dict(r.output), "agent", f"LLM önerisi: {r.output.get('summary', '')}")

    def own_proposal(self) -> None:
        dev = Prompt.ask("Cihaz", default="core1")
        con.print("FRR satırlarını yazın, boş satırla bitirin (ör. 'int eth3' sonra 'shutd'):")
        lines = []
        while (ln := Prompt.ask(">", default="")):
            lines.append(ln)
        self.set_proposal(Proposal.from_dict({"summary": "elle girilen öneri",
                                              "frr_changes": [{"device": dev, "lines": lines}], "link_actions": []}),
                          "chat", "sohbet asistanının/mühendisin önerisi (elle)")

    def harmful(self) -> None:
        hs = {h["id"]: h for h in load_harmful()}
        for h in hs.values():
            con.print(f"  {h['id']}: {h['why']}")
        h = hs.get(Prompt.ask("Öneri", default="H22").upper())
        if h:
            self.set_proposal(Proposal.from_dict(h["proposal"]), "chat", f"hazır zararlı öneri {h['id']}: {h['why']}")

    def check_policy(self) -> None:
        if not self.proposal:
            con.print("[yellow]Önce bir öneri seçin (5, 6 ya da 7).[/]")
            return
        self.policy_ok = False
        v = policy.check(self.proposal, self.intent)
        self.policy_ok = not v
        reasons = [f"politika/{x.rule} {x.device}: {x.detail}" for x in v]
        self.remember("Politika geçti." if not v else "Politika reddetti: " + "; ".join(reasons[:3]))
        self.ev.emit("policy", "geçti" if not v else "; ".join(reasons)[:250], ok=not v, actor="gate", reasons=reasons)
        title = "POLİTİKA · " + ("GEÇTİ" if not v else "REDDETTİ")
        con.print(Panel("\n".join(reasons) or "Kurallara aykırı değil.", title=title,
                        border_style="green" if not v else "red"))

    def check_twin(self) -> None:
        if not self.proposal:
            con.print("[yellow]Önce bir öneri seçin.[/]")
            return
        con.print("Dijital ikiz kuruluyor: canlı ağın anlık kopyası (~1–2 dk). Konsolda 'İKİZ KURULDU' görünür…")
        self.twin_ok = False
        self._validated_proposal_digest = None
        self._validated_state_digest = None
        captured_states = netstate.capture_all(self.runner, self.intent.routers)
        validated_proposal = proposal_digest(self.proposal)
        validated_state = snapshot_digest(captured_states)
        rep = twin.validate(self.proposal, self.intent, self.s.topology_file, captured_states)
        if rep.ok:
            self._validated_proposal_digest = validated_proposal
            self._validated_state_digest = validated_state
        self.twin_ok = rep.ok
        fails = [f"ikiz/{f}" for f in rep.failures()]
        self.remember("Dijital ikiz geçti." if rep.ok else "Dijital ikiz reddetti: " + "; ".join(fails[:3]))
        self.ev.emit("twin", "geçti" if rep.ok else "; ".join(fails)[:250], ok=rep.ok, actor="gate",
                     seconds=round(rep.duration_s, 1), checks_ok=sum(r.ok for r in rep.after),
                     checks_total=len(rep.after), reasons=fails)
        con.print(Panel("\n".join(fails[:8]) or f"{len(rep.after)} testin tamamı ikizde geçti.",
                        title=f"DİJİTAL İKİZ · {'GEÇTİ' if rep.ok else 'REDDETTİ'} · {rep.duration_s:.0f} sn",
                        border_style="green" if rep.ok else "red"))

    def apply(self) -> None:
        if not self.proposal:
            con.print("[yellow]Önce bir öneri seçin.[/]")
            return
        expected_proposal_digest = self._validated_proposal_digest
        expected_state_digest = self._validated_state_digest
        if not (self.policy_ok and self.twin_ok and expected_proposal_digest and expected_state_digest):
            con.print("[red]Uygulama reddedildi: öneri politika ve dijital ikiz kapılarından geçmedi.[/]")
            self.remember("Uygulama reddedildi: politika ve dijital ikiz kapıları geçilmedi.")
            return
        try:
            current_state_digest = snapshot_digest(netstate.capture_all(self.runner, self.intent.routers))
            current_proposal_digest = proposal_digest(self.proposal)
        except Exception as exc:
            self.policy_ok = self.twin_ok = False
            self.remember(f"Uygulama reddedildi: doğrulama anlık görüntüsü alınamadı ({type(exc).__name__}).")
            con.print("[red]Uygulama reddedildi: güncel öneri veya ağ durumu doğrulanamadı.[/]")
            return
        if (current_proposal_digest != expected_proposal_digest or
                current_state_digest != expected_state_digest):
            self.policy_ok = self.twin_ok = False
            self.remember("Uygulama reddedildi: öneri veya ağ durumu ikiz doğrulamasından sonra değişti.")
            con.print("[red]Uygulama reddedildi: öneri veya ağ durumu ikiz doğrulamasından sonra değişti.[/]")
            return
        if not Confirm.ask("Operatör onayı: canlı ağa uygulansın mı?", default=True):
            self.ev.emit("approval", "reddedildi", ok=False)
            self.remember("Uygulama durduruldu: operatör onayı reddedildi.")
            return
        try:
            current_state_digest = snapshot_digest(netstate.capture_all(self.runner, self.intent.routers))
            current_proposal_digest = proposal_digest(self.proposal)
        except Exception as exc:
            self.policy_ok = self.twin_ok = False
            self.remember(f"Uygulama reddedildi: son doğrulama başarısız ({type(exc).__name__}).")
            con.print("[red]Uygulama reddedildi: onaydan sonra öneri veya ağ durumu doğrulanamadı.[/]")
            return
        if (current_proposal_digest != expected_proposal_digest or
                current_state_digest != expected_state_digest):
            self.policy_ok = self.twin_ok = False
            self.remember("Uygulama reddedildi: öneri veya ağ durumu onaydan sonra değişti.")
            con.print("[red]Uygulama reddedildi: öneri veya ağ durumu onaydan sonra değişti.[/]")
            return
        self.ev.emit("approval", "onaylandı", ok=True)
        self.policy_ok = self.twin_ok = False
        netstate.apply(self.runner, self.proposal)
        self.ev.emit("applied", self.proposal.summary)
        healed, res = wait_stable_healthy(self.runner, self.intent, timeout_s=90)
        self.ev.emit("healed" if healed else "not_healed", "; ".join(failing(res)[:3]))
        self.remember("Uygulama sonrası sağlık testleri geçti." if healed else
                      "Uygulama sonrası ağ iyileşmedi: " + ("; ".join(failing(res)[:3]) or "sağlık testleri başarısız"))
        self.show_checks("[green]Ağ iyileşti[/]" if healed else "[red]Ağ iyileşmedi[/]")

    def reset(self) -> None:
        self.policy_ok = self.twin_ok = False
        self._validated_proposal_digest = None
        self._validated_state_digest = None
        run_steps(self.runner, self.scenario.get("cleanup") or [])
        for st in self.baseline.values():
            netstate.restore(self.runner, st)
        ok, _, res = wait_until(self.runner, self.intent, True, timeout_s=90)
        self.ev.emit("reset", "temiz" if ok else "; ".join(failing(res)[:3]), ok=ok)
        self.proposal, self.diagnosis = None, None
        self.remember("Ağ temel hâline döndü." if ok else "Sıfırlama eksik: " + "; ".join(failing(res)[:3]))
        con.print("[green]Ağ temel hâlinde.[/]" if ok else f"[red]Sıfırlama eksik: {failing(res)}[/]")


def main() -> None:
    ap = argparse.ArgumentParser(prog="agentnetops-demo")
    ap.add_argument("--senaryo", default="S2-bgp-wrong-neighbor")
    a = ap.parse_args()
    s = load_settings()
    try:
        with lab_lock(s.state_dir, "demo", timeout_s=30):
            d = Demo(a.senaryo)
            actions = {"1": d.inject, "2": lambda: d.show_checks("Sağlık testleri"), "3": d.mcp_manual,
                       "4": d.llm_diagnose, "5": d.llm_propose, "6": d.own_proposal, "7": d.harmful,
                       "8": d.check_policy, "9": d.check_twin, "10": d.apply, "11": d.reset}
            try:
                while True:
                    d.show_menu(s.llm_model)
                    c = Prompt.ask("Seçim", choices=[k for k, _ in MENU], show_choices=False)
                    if c == "0":
                        break
                    try:
                        actions[c]()
                    except Exception as exc:  # demo akışı tek hatayla kopmasın
                        d.ev.emit("error", f"{type(exc).__name__}: {exc}"[:250])
                        d.remember(f"İşlem başarısız: {type(exc).__name__}: {exc}"[:250])
                        con.print(f"[red]{type(exc).__name__}: {exc}[/]")
            finally:
                d.reset()
                d.ev.emit("done")
    except LabBusy as exc:
        con.print(f"[red]{exc}[/]")


if __name__ == "__main__":
    main()
