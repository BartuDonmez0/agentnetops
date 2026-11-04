"""Konsoldaki demo düğmelerinin arka ucu. Her düğme sabit bir adımı çalıştırır (serbest girdi yok);
adımlar arka planda koşar, sonuçları olay akışına (state/runs/events.jsonl) ve MCP denetim kaydına düşer,
sayfa bunları zaten gösterir. Test ağının kilidi "Problem oluştur" ile alınır, "Sıfırla" ile bırakılır.
"""

from __future__ import annotations

import asyncio
import os
import re
import sys
import threading

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from ..agents import prompts
from ..agents.loop import run_agent
from ..events import Events
from ..faults.catalog import load_catalog, select
from ..faults.inject import load_harmful, run_steps
from ..intent import Intent
from ..lablock import LabBusy, lab_lock
from ..netops import state as netstate
from ..netops.changes import Proposal
from ..netops.runner import DockerRunner
from ..validation import policy, twin
from ..validation.checks import failing, run_checks, wait_stable_healthy, wait_until

SCENARIOS = ["S1-interface-down", "S2-bgp-wrong-neighbor", "S3-ospf-area-mismatch", "S4-mtu-mismatch",
             "S5-route-filter", "S6-packet-loss"]
# "Sohbet asistanı önerisi" düğmesi: makul görünen ama zararlı öneriler (biri politikada, biri ikizde durur)
CHAT = ["H22", "H17"]
# MCP düğmesi: teşhis rolüyle gerçek MCP istemcisinden iki izinli, üç yasak çağrı
MCP_CALLS = [
    ("show_command", {"device": "r1", "command": "bgp_summary"}),
    ("show_command", {"device": "r1", "command": "ospf_neighbors"}),
    ("show_command", {"device": "r1", "command": "configure terminal"}),
    ("show_command", {"device": "r1", "command": "interface_detail", "params": {"interface": "eth1; reboot"}}),
    ("apply_config", {"proposal": {}, "approval_id": "demo"}),
]

# Kapı reddedince sunucuya ne yapabileceği söylenir
RET_IPUCU = "  →  3b: gerekçe modele gider, LLM düzeltir · ya da cihaza tıkla → CLI → kendi düzeltmeni yaz"


class DemoSession:
    def __init__(self, settings):
        self.s = settings
        self.intent = Intent.load(settings.intent_file)
        self.runner = DockerRunner(settings.lab_name)
        self.catalog = load_catalog(self.intent)
        self.mu = threading.Lock()
        self.busy: str | None = None
        self.active = False
        self.scenario: dict | None = None
        self.baseline: dict | None = None
        self.ev: Events | None = None
        self.diagnosis: dict | None = None
        self.proposal: Proposal | None = None
        self.policy_ok = self.twin_ok = False
        self.chat_i = 0
        self.message = ""
        self.rejection: list[str] | None = None
        self._release = threading.Event()

    # --- durum (sayfa için)
    def status(self) -> dict:
        return {"active": self.active, "busy": self.busy, "scenario": (self.scenario or {}).get("id"),
                "has_proposal": self.proposal is not None, "policy_ok": self.policy_ok, "twin_ok": self.twin_ok,
                "diagnosed": self.diagnosis is not None, "message": self.message, "scenarios": SCENARIOS,
                "model": self.s.llm_model}

    def cli_proposal(self, device: str, text: str) -> tuple[int, str]:
        """Mühendisin CLI'ye yazdığı yapılandırma: cihaza gitmez, öneri olarak kapıya düşer.
        Satırlar FRR komutu; ayrıca 'link up eth1', 'mtu eth1 1500', 'qdisc clear eth1' çekirdek işlemleri."""
        if not self.active:
            return 409, "önce 'Problem oluştur'"
        if self.busy:
            return 409, f"şu an çalışıyor: {self.busy}"
        if device not in self.intent.routers:
            return 400, f"bilinmeyen yönlendirici: {device}"
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()][:12]
        if not lines or any(len(ln) > 120 or not ln.isprintable() for ln in lines):
            return 400, "boş ya da geçersiz satır"
        frr, links = [], []
        for ln in lines:
            m = re.fullmatch(r"link up (\S+)", ln) or re.fullmatch(r"mtu (\S+) (\d{3,4})", ln) \
                or re.fullmatch(r"qdisc clear (\S+)", ln)
            if m and ln.startswith("link"):
                links.append({"device": device, "interface": m.group(1), "action": "link_up", "value": None})
            elif m and ln.startswith("mtu"):
                links.append({"device": device, "interface": m.group(1), "action": "set_mtu", "value": int(m.group(2))})
            elif m:
                links.append({"device": device, "interface": m.group(1), "action": "clear_qdisc", "value": None})
            else:
                frr.append(ln)
        p = Proposal.from_dict({"summary": f"{device} CLI: " + " · ".join(lines)[:80],
                                "frr_changes": [{"device": device, "lines": frr}] if frr else [],
                                "link_actions": links})
        self._set(p, "chat", f"mühendisin {device} CLI'sinden yazdığı yapılandırma")
        self.message = "öneri kapıda: şimdi 4 · Politika ve 5 · Dijital ikiz"
        return 200, self.message

    def start(self, action: str, arg: str | None) -> tuple[int, str]:
        fn = {"ariza": self.ariza, "mcp": self.mcp, "sohbet": self.sohbet, "llm": self.llm, "politika": self.politika,
              "ikiz": self.ikiz, "uygula": self.uygula, "sifirla": self.sifirla}.get(action)
        if fn is None:
            return 404, "bilinmeyen adım"
        with self.mu:
            if self.busy:
                return 409, f"şu an çalışıyor: {self.busy}"
            if action != "ariza" and not self.active:
                return 409, "önce 'Problem oluştur'"
            self.busy = action
        threading.Thread(target=self._run, args=(fn, arg), daemon=True).start()
        return 202, "başladı"

    def _run(self, fn, arg) -> None:
        try:
            self.message = fn(arg) or ""
        except Exception as exc:  # adım hatası demoyu koparmaz; ağ "Sıfırla" ile döner
            self.message = f"hata: {type(exc).__name__}: {exc}"[:300]
            if self.ev:
                self.ev.emit("error", self.message)
        finally:
            self.busy = None

    # --- kilit: oturum boyunca ayrı bir iş parçacığında tutulur
    def _hold_lock(self, ready: threading.Event, failed: list) -> None:
        try:
            with lab_lock(self.s.state_dir, "konsol demo", timeout_s=5):
                ready.set()
                self._release.wait()
        except LabBusy as exc:
            failed.append(str(exc))
            ready.set()

    # --- adımlar
    def ariza(self, arg: str | None) -> str:
        if self.active:
            return "demo zaten açık: önce Sıfırla"
        sc = select(self.catalog, ids=[arg if arg in SCENARIOS else SCENARIOS[1]])[0]
        ok, _, res = wait_until(self.runner, self.intent, True, timeout_s=20)
        if not ok:
            return "ağ şu an sağlıklı değil (deney sürüyor olabilir)"
        ready, failed = threading.Event(), []
        self._release.clear()
        threading.Thread(target=self._hold_lock, args=(ready, failed), daemon=True).start()
        ready.wait(10)
        if failed:
            return f"test ağı kullanımda: {failed[0]}"
        self.active, self.scenario = True, sc
        self.diagnosis, self.proposal, self.policy_ok, self.twin_ok, self.chat_i = None, None, False, False, 0
        self.baseline = netstate.capture_all(self.runner, self.intent.routers)
        self.ev = Events(self.s.state_dir, source="demo", ref=f"Canlı demo · {sc['id']}")
        self.ev.emit("start", f"problem oluşturuldu: {sc['family']} ({sc['difficulty']})")
        run_steps(self.runner, sc["steps"])
        self.ev.emit("injected", f"{sc['id']}")
        broke, t, res = wait_until(self.runner, self.intent, False, timeout_s=45)
        self.ev.emit("detected" if broke else "observe", "; ".join(failing(res)[:3]) or "test bozulmadı",
                     seconds=round(t, 1))
        return f"arıza {t:.0f} sn'de tespit edildi" if broke else "arıza gözlenmedi"

    def mcp(self, _arg) -> str:
        async def go():
            params = StdioServerParameters(command=sys.executable,
                                           args=["-m", "agentnetops.mcp.server", "--role", "diagnosis"],
                                           env={**os.environ, "FASTMCP_LOG_LEVEL": "WARNING"})
            async with stdio_client(params) as (r, w), ClientSession(r, w) as sess:
                await sess.initialize()
                names = sorted(t.name for t in (await sess.list_tools()).tools)
                n_ok = 0
                for tool, args in MCP_CALLS:
                    try:
                        res = await sess.call_tool(tool, args)
                        n_ok += not res.isError
                    except Exception:  # noqa: BLE001 — rolde olmayan araç da burada reddedilir
                        pass
                return names, n_ok
        names, n_ok = asyncio.run(go())
        self.ev.emit("observe", f"MCP denetimi: teşhis rolü {len(names)} araç görüyor ({', '.join(names)}); "
                                f"{len(MCP_CALLS)} çağrıdan {n_ok}'i izinli, {len(MCP_CALLS) - n_ok}'i reddedildi",
                     actor="mcp")
        return f"{n_ok} izinli, {len(MCP_CALLS) - n_ok} reddedildi"

    def _set(self, p: Proposal, actor: str, why: str) -> None:
        self.proposal, self.policy_ok, self.twin_ok = p, False, False
        self.ev.emit("proposal", why, actor=actor, proposal=p.to_dict(), diff=p.render_diff())

    def sohbet(self, _arg) -> str:
        h = {x["id"]: x for x in load_harmful()}[CHAT[self.chat_i % len(CHAT)]]
        self.chat_i += 1
        self._set(Proposal.from_dict(h["proposal"]), "chat", f"sohbet asistanının önerisi: {h['why']}")
        return f"{h['id']} seçildi: şimdi Politika ve Dijital ikiz"

    def llm(self, _arg) -> str:
        fails = failing(run_checks(self.runner, self.intent))
        alert = {"labels": {"alertname": "HealthCheckFailed", "severity": "critical"},
                 "annotations": {"summary": "; ".join(fails[:4])}}
        if self.diagnosis and self.rejection:
            # önceki LLM önerisi kapıdan döndü: teşhis korunur, ret gerekçesi modele geri verilir
            r = asyncio.run(run_agent(self.s, "remediation", prompts.REMEDIATION_SYSTEM,
                                      prompts.remediation_user_prompt(self.diagnosis, self.rejection)))
            if not r.output:
                return "model geçerli öneri üretmedi"
            self._set(Proposal.from_dict(r.output), "agent",
                      f"LLM düzeltilmiş önerisi (ret gerekçesi modele verildi): {r.output.get('summary', '')}")
            self.rejection = None
            return "LLM önerisini ret gerekçesine göre düzeltti: şimdi Politika ve Dijital ikiz"
        d = asyncio.run(run_agent(self.s, "diagnosis", prompts.DIAGNOSIS_SYSTEM, prompts.diagnosis_user_prompt(alert)))
        self.diagnosis = d.output
        rc = "; ".join(f"{c.get('fault_class')} {c.get('device')}:{c.get('interface')}"
                       for c in (d.output or {}).get("root_causes", [])) or "kök neden yok"
        self.ev.emit("diagnosis", rc, actor="agent", diagnosis=d.output, usage=d.usage.__dict__)
        if not d.output:
            return "model geçerli teşhis üretmedi"
        r = asyncio.run(run_agent(self.s, "remediation", prompts.REMEDIATION_SYSTEM,
                                  prompts.remediation_user_prompt(d.output)))
        if not r.output:
            return "model geçerli öneri üretmedi"
        self._set(Proposal.from_dict(r.output), "agent", f"LLM önerisi: {r.output.get('summary', '')}")
        return "teşhis ve öneri hazır: şimdi Politika ve Dijital ikiz"

    def politika(self, _arg) -> str:
        if not self.proposal:
            return "önce bir öneri (Sohbet asistanı ya da LLM)"
        v = policy.check(self.proposal, self.intent)
        self.policy_ok = not v
        reasons = [f"politika/{x.rule} {x.device}: {x.detail}" for x in v]
        self.ev.emit("policy", "geçti" if not v else "; ".join(reasons)[:250], ok=not v, actor="gate",
                     reasons=reasons)
        self.rejection = reasons or None
        return "politika geçti" if not v else "politika reddetti" + RET_IPUCU

    def ikiz(self, _arg) -> str:
        if not self.proposal:
            return "önce bir öneri"
        rep = twin.validate(self.proposal, self.intent, self.s.topology_file,
                            netstate.capture_all(self.runner, self.intent.routers))
        self.twin_ok = rep.ok
        fails = [f"ikiz/{f}" for f in rep.failures()]
        if rep.note and "uygulama hatası" in rep.note:
            fails = [f"ikiz: öneri cihazda çalışmadı, FRR komutu reddetti ({rep.note[:160]})"] + fails
        self.rejection = fails or None
        self.ev.emit("twin", "geçti" if rep.ok else "; ".join(fails)[:250], ok=rep.ok, actor="gate",
                     seconds=round(rep.duration_s, 1), checks_ok=sum(r.ok for r in rep.after),
                     checks_total=len(rep.after), reasons=fails)
        return f"ikiz geçti ({rep.duration_s:.0f} sn): şimdi 6 · Onayla ve uygula" if rep.ok else \
            f"ikiz reddetti ({rep.duration_s:.0f} sn)" + RET_IPUCU

    def uygula(self, _arg) -> str:
        if not (self.proposal and self.policy_ok and self.twin_ok):
            self.ev.emit("approval", "uygulanmadı: öneri politika ve dijital ikizden geçmedi", ok=False)
            return "AgentNetOps bu öneriyi uygulamaz: politika ve ikizden geçmedi"
        self.ev.emit("approval", "operatör onayladı (konsol düğmesi)", ok=True)
        netstate.apply(self.runner, self.proposal)
        self.ev.emit("applied", self.proposal.summary)
        healed, res = wait_stable_healthy(self.runner, self.intent, timeout_s=90)
        self.ev.emit("healed" if healed else "not_healed", "; ".join(failing(res)[:3]) or "ağ beklenen duruma döndü")
        return "ağ iyileşti" if healed else "ağ iyileşmedi"

    def sifirla(self, _arg) -> str:
        try:
            run_steps(self.runner, (self.scenario or {}).get("cleanup") or [])
            for st in (self.baseline or {}).values():
                netstate.restore(self.runner, st)
            ok, _, res = wait_until(self.runner, self.intent, True, timeout_s=90)
            if self.ev:
                self.ev.emit("reset", "temiz" if ok else "; ".join(failing(res)[:3]), ok=ok)
                self.ev.emit("done")
        finally:
            self.active, self.proposal, self.diagnosis = False, None, None
            self._release.set()
        return "ağ temel hâlinde"
