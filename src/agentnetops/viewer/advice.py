"""LLM tavsiyesini doğrula: ChatGPT/Claude/Codex'ten kopyalanan komutlar canlıya gitmeden önce sınanır.

Gerçek hayatta ekipler LLM'i yalnız sohbet/tavsiye için kullanır; önerdiği komutu elle uygular. Burada tavsiye
(1) değişiklik önerisine çevrilir, (2) politika kurallarından geçer, (3) istenirse dijital ikizde tüm sağlık
testleriyle sınanır. Hiçbir adım canlı ağı değiştirmez; sonuç "uygulanabilir / reddedildi + gerekçe"dir.

Tanınan biçimler (serbest metin, satır satır):
  cihaz: edge1 | [edge1] | ### edge1        sonraki satırların cihazı
  edge1(config-if)# ip ospf cost 10          istem ön eki atılır, cihaz istemden alınır
  vtysh -c "conf t" -c "interface eth1" ...  -c argümanları FRR satırı olur
  nft insert rule inet filter forward ...    firewall değişikliği (nft ön eki isteğe bağlı)
  ip link set eth1 up | ip link set eth1 mtu 1500 | tc qdisc del dev eth1 root
  bridge vlan add dev eth2 vid 10 pvid untagged
Metinde kod bloğu (```) varsa yalnız bloğun içi komut sayılır (LLM'in açıklama satırları atlanır).
Tanınmayan kabuk komutları (rm, iptables, systemctl …) "desteklenmeyen komut" olarak reddedilir.
"""

from __future__ import annotations

import re
import shlex
import threading
import time
import uuid

from ..intent import Intent
from ..netops import state as netstate
from ..netops.changes import FrrChange, FwChange, LinkAction, Proposal
from ..netops.runner import DockerRunner
from ..validation import policy, twin
from .lab_console import _audit

SHOW = re.compile(r"^(do\s+)?(show|sh|ping|traceroute|mtr|tcpdump|dig|curl|nft\s+(-a\s+)?list"
                  r"|ip\s+(-\S+\s+)*(a|addr|r|route|link|neigh)(\s+show)?\s*$|conntrack\s+-[LCS])\b", re.I)
# Explicit Linux show forms returned by the model; these are notes, never executed here.
IP_SHOW = re.compile(r"^ip(?:\s+-(?:br|brief|s|stats|j|json|d|details|4|6|o|oneline))*"
                     r"\s+(?:a|addr|address|link)\s+show"
                     r"(?:\s+(?:dev\s+)?[A-Za-z0-9][A-Za-z0-9_.:@-]{0,63})?$")
SKIP = re.compile(r"^(conf(igure)?( t(erminal)?)?|end|vtysh|enable|exit-vtysh|sudo -i|```\w*|```)$", re.I)
PROMPT = re.compile(r"^(?:root@)?([A-Za-z0-9_.-]+)(?:\([a-z0-9-]+\))?(?::\S*)?[#>$]\s*(.*)$")
DEVICE_LINE = re.compile(r"^(?:(?:cihaz|device)\s*[:=]\s*(\S+)|\[(\S+)\]|#{2,}\s*(\S+))\s*$", re.I)
NFT = re.compile(r"^(?:nft\s+)?((?:add|insert|delete|replace)\s+rule\s+.+|flush\s+\S+.*"
                 r"|delete\s+(?:table|chain)\s+.+)$")
SHELL_WORDS = re.compile(r"^(ip|tc|bridge|iptables|ip6tables|systemctl|service|rm|mv|cp|echo|sed|cat|kill|reboot|"
                         r"shutdown|docker|apt|apk|yum|curl|wget|chmod|chown|sysctl|ethtool|ifconfig|route)(?=\s|$)")

_JOBS: dict[str, dict] = {}
_TWIN_LOCK = threading.Lock()     # ikiz lab'ı tek: aynı anda tek doğrulama


def parse(text: str, device: str, intent: Intent) -> tuple[Proposal, list[str], list[str]]:
    """(öneri, tanınmayan/desteklenmeyen satırlar, bilgi notları)."""
    frr: dict[str, list[str]] = {}
    fw: dict[str, list[str]] = {}
    links: list[LinkAction] = []
    bad, notes = [], []
    cur = device
    fenced = "```" in text            # LLM cevabı: açıklama + kod bloğu → yalnız bloğun içi komuttur
    inside = False
    for raw in text.splitlines():
        line = raw.strip().rstrip(";")
        if line.startswith("```"):
            inside = not inside
            continue
        if not line or line.startswith(("!", "//", "# ")) and not line.startswith("##"):
            continue
        m = DEVICE_LINE.match(line) or DEVICE_LINE.match(line.strip("*`: "))
        if m:
            name = next(g for g in m.groups() if g)
            if name in intent.nodes:
                cur = name
                continue
        if fenced and not inside:
            continue
        m = PROMPT.match(line)
        if m and m.group(1) in intent.nodes:
            cur, line = m.group(1), m.group(2).strip()
            if not line:
                continue
        if SKIP.match(line):
            continue
        if SHOW.match(line) or IP_SHOW.fullmatch(line):              # doğrulama komutu: ağı değiştirmez, öneriye girmez
            notes.append(f"doğrulama komutu ({cur or '-'}): {line}")
            continue
        if line.startswith("vtysh") and " -c " in line:
            try:
                parts = shlex.split(line)
            except ValueError:
                bad.append(raw)
                continue
            for i, w in enumerate(parts):
                if w == "-c" and i + 1 < len(parts) and not SKIP.match(parts[i + 1]):
                    frr.setdefault(cur, []).append(parts[i + 1])
            continue
        m = NFT.match(line)
        if m and (line.startswith("nft ") or cur in intent.firewalls):
            fw.setdefault(cur, []).append(m.group(1))
            continue
        w = line.split()
        if line.startswith("ip link set"):
            args = [x for x in w[3:] if x != "dev"]
            if len(args) >= 2 and args[1] == "up":
                links.append(LinkAction(cur, args[0], "link_up"))
                continue
            if len(args) >= 3 and args[1] == "mtu" and args[2].isdigit():
                links.append(LinkAction(cur, args[0], "set_mtu", int(args[2])))
                continue
        if line.startswith("tc qdisc del dev") and len(w) >= 5:
            links.append(LinkAction(cur, w[4], "clear_qdisc"))
            continue
        if line.startswith("bridge vlan add dev") and "vid" in w:
            links.append(LinkAction(cur, w[4], "set_access_vlan", int(w[w.index("vid") + 1])))
            continue
        if line.startswith("bridge vlan del"):
            notes.append(f"atlandı (set_access_vlan eski VLAN'ı zaten kaldırır): {line}")
            continue
        if SHELL_WORDS.match(line):
            bad.append(f"{cur}: {line}")
            continue
        if cur not in intent.devices:
            bad.append(f"cihaz belirtilmedi ya da FRR cihazı değil ({cur or '-'}): {line}")
            continue
        frr.setdefault(cur, []).append(line)
    prop = Proposal("LLM tavsiyesi", [FrrChange(d, tuple(ls)) for d, ls in frr.items()], links,
                    "operatörün yapıştırdığı tavsiye", [FwChange(d, tuple(ls)) for d, ls in fw.items()])
    return prop, bad, notes


def start(settings, body: dict) -> tuple[int, dict]:
    intent = Intent.load(settings.intent_file)
    text = str(body.get("text", ""))[:8000]
    device = str(body.get("device") or "")
    prop, bad, notes = parse(text, device, intent)
    # A read-only answer is not a failed change; policy still rejects empty writes elsewhere.
    viol = policy.check(prop, intent) if prop.devices else []
    job = {"id": uuid.uuid4().hex[:10], "ts": time.time(), "diff": prop.render_diff(), "devices": sorted(prop.devices),
           "unsupported": bad, "notes": notes,
           "policy": [{"rule": v.rule, "device": v.device, "detail": v.detail} for v in viol],
           "stage": "bitti", "verdict": None, "twin": None}
    if bad:
        job["verdict"] = "reddedildi: desteklenmeyen komut (kabuk komutları ağ değişikliğine çevrilemez)"
    elif viol:
        job["verdict"] = "reddedildi: politika"
    elif not prop.devices:
        job["verdict"] = "değişiklik bulunamadı (yalnız gösterme komutları mı?)"
    elif body.get("twin"):
        job["stage"] = "ikiz"
        threading.Thread(target=_twin_job, args=(settings, intent, prop, job), daemon=True).start()
    else:
        job["verdict"] = "politikadan geçti (ikizde denenmedi)"
    _JOBS[job["id"]] = job
    _audit(settings, {"ts": job["ts"], "device": ",".join(job["devices"]), "mode": "tavsiye", "cmd": text[:2000],
                      "verdict": job["verdict"] or "ikizde"})
    return 200, job


def _twin_job(settings, intent: Intent, prop: Proposal, job: dict) -> None:
    if not _TWIN_LOCK.acquire(blocking=False):
        job.update(stage="bitti", verdict="ikiz meşgul: başka bir doğrulama sürüyor, biraz sonra tekrar dene")
        return
    try:
        runner = DockerRunner(settings.lab_name)
        snap = netstate.capture_all(runner, intent.routers)
        rep = twin.validate(prop, intent, settings.topology_file, snap)
        job["twin"] = {"ok": rep.ok, "seconds": round(rep.duration_s), "failures": rep.failures()[:30],
                       "checks_ok": sum(r.ok for r in rep.after), "checks_total": len(rep.after),
                       "baseline_red": [f"{r.name}: {r.detail}" for r in rep.baseline if not r.ok][:20],
                       "note": rep.note}
        job["verdict"] = "uygulanabilir: politika ve dijital ikiz geçti" if rep.ok else "reddedildi: dijital ikiz"
    except Exception as exc:  # noqa: BLE001 - operatöre neden döndürülür
        job["verdict"] = f"ikiz hatası: {type(exc).__name__}: {str(exc)[:300]}"
    finally:
        job["stage"] = "bitti"
        _TWIN_LOCK.release()


def status(job_id: str) -> tuple[int, dict]:
    job = _JOBS.get(job_id)
    return (200, job) if job else (404, {"error": "iş bulunamadı"})
