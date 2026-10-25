"""Operatör için "ne oldu?" açıklamaları. LLM kullanmaz: topoloji durumundan (topology_state.build çıktısı)
kurallarla düz Türkçe tespit, olası neden, kullanıcı etkisi ve ilk bakılacak (salt okunur) komut üretir.

Amaç teşhis ajanının yerini almak değil; operatörün ekrana ilk baktığında 5 saniyede durumu anlamasıdır.
Kurallar deterministiktir ve testlidir (tests/test_insights.py).
"""

from __future__ import annotations

CRITICAL, WARNING, INFO, OK = "critical", "warning", "info", "ok"

# Link türüne göre "komşuluk yok ama link açık" durumunun olası konfigürasyon nedenleri
CAUSES = {
    "ospf": "OSPF alanı, hello/dead zamanlayıcıları, MTU, pasif arayüz ya da kimlik doğrulama uyuşmazlığı",
    "ebgp": "BGP komşu adresi, uzak AS, zamanlayıcı ya da giriş/çıkış politikası",
    "ibgp": "BGP komşu adresi, uzak AS ya da yeniden dağıtım",
}
FIRST_LOOK = {
    "ospf": "show ip ospf interface {if}",
    "ebgp": "show bgp neighbor {peer}",
    "ibgp": "show bgp neighbor {peer}",
}


def _finding(severity: str, title: str, cause: str = "", look: list[str] | None = None, where: list[str] | None = None
             ) -> dict:
    return {"severity": severity, "title": title, "cause": cause, "look": look or [], "where": where or []}


def explain(topo: dict) -> dict:
    """{'headline', 'impact', 'severity', 'findings': [...]} döner."""
    if topo.get("error") or not topo.get("links"):
        return {"headline": "Veri bekleniyor", "impact": "bilinmiyor", "severity": INFO,
                "findings": [_finding(INFO, topo.get("error") or "Topoloji verisi henüz yok")]}

    findings: list[dict] = []
    for lk in topo["links"]:
        a, b = f"{lk['a']}:{lk['a_if']}", f"{lk['b']}:{lk['b_if']}"
        if lk["state"] == "down":
            findings.append(_finding(
                CRITICAL, f"{lk['a']} ↔ {lk['b']} linki kapalı ({lk['reason']})",
                "arayüz idari ya da fiziksel olarak kapalı",
                [f"{lk['a']}: show interface {lk['a_if']}"], [lk["a"], lk["b"]]))
        elif lk["state"] == "degraded":
            proto = lk["protocol"]
            look = []
            if proto == "ospf":
                look = [f"{lk['a']}: " + FIRST_LOOK[proto].format(**{"if": lk["a_if"]}),
                        f"{lk['b']}: " + FIRST_LOOK[proto].format(**{"if": lk["b_if"]})]
            elif proto in FIRST_LOOK:
                look = [f"{lk['a']}: " + FIRST_LOOK[proto].format(peer=lk["b_ip"])]
            findings.append(_finding(
                WARNING, f"{lk['a']} – {lk['b']}: link açık ama {('OSPF' if proto == 'ospf' else 'BGP')} "
                         f"komşuluğu kurulu değil ({a} ↔ {b})",
                f"büyük olasılıkla yapılandırma hatası: {CAUSES.get(proto, 'protokol ayarı')}", look,
                [lk["a"], lk["b"]]))

    nh_exp = topo.get("default_nh_expected", {})
    for n in topo.get("nodes", []):
        want = nh_exp.get(n["id"])
        got = n.get("default_nh") or []
        if want and got and sorted(got) != sorted(want):
            extra = sorted(set(got) - set(want))
            findings.append(_finding(
                WARNING, f"{n['id']} varsayılan rotayı {', '.join(got)} üzerinden alıyor (beklenen {', '.join(want)})",
                ("eşit maliyetli ikinci yol oluşmuş: kenar yönlendiricide varsayılan rota dağıtımı ya da OSPF maliyeti "
                 "değişmiş olabilir") if extra and len(got) > len(want) else
                "birincil çıkış kullanılamıyor; trafik yedek kenara kaymış",
                [f"{n['id']}: show ip route 0.0.0.0/0"], [n["id"]]))

    lossy = [p for p in topo.get("probes", []) if p.get("loss") not in (None, 0, 0.0)]
    cut = [p for p in lossy if p["loss"] >= 1.0]
    partial = [p for p in lossy if p["loss"] < 1.0]
    for p in cut:
        findings.append(_finding(CRITICAL, f"{p['source']} → {p['target']} erişimi KESİK",
                                 "yol üzerinde kara delik, filtre ya da tüm yolların kapanması",
                                 [f"{p['source']}: traceroute {p['target']}"], [p["source"]]))
    for p in partial:
        findings.append(_finding(WARNING, f"{p['source']} → {p['target']} paket kaybı %{round(p['loss'] * 100)}",
                                 "link kalitesi (hata/kuyruk) ya da yol üzerinde kayıplı bir arayüz",
                                 [f"{p['source']}: ping {p['target']}"], [p["source"]]))

    deviations = [p for p in topo.get("paths", []) if p.get("ok") is False]
    if deviations:
        names = ", ".join(f"{p['source']}→{p['target']}" for p in deviations[:3])
        findings.append(_finding(
            INFO if not cut else WARNING,
            f"{len(deviations)} akış beklenmeyen yoldan gidiyor ({names}{'…' if len(deviations) > 3 else ''})",
            "ağ yedekliliği devrede: birincil yol kullanılamıyor ya da maliyet değişmiş",
            [f"{deviations[0]['source']}: traceroute {deviations[0]['target']}"],
            sorted({h for p in deviations for h in (p.get("observed") or [])})))

    if cut:
        impact, sev = "kesinti: kullanıcı erişimi etkilendi", CRITICAL
    elif partial:
        impact, sev = "kısmi: paket kaybı var", WARNING
    elif findings:
        impact, sev = "yok: yedek yol devrede, kullanıcı erişimi sürüyor", WARNING
    else:
        impact, sev = "yok", OK
    order = {CRITICAL: 0, WARNING: 1, INFO: 2, OK: 3}
    findings.sort(key=lambda f: order[f["severity"]])
    if not findings:
        headline = "Her şey beklendiği gibi: tüm linkler, komşuluklar, yollar ve erişim testleri sağlıklı"
        findings = [_finding(OK, headline)]
    else:
        headline = findings[0]["title"]
    return {"headline": headline, "impact": impact, "severity": sev, "findings": findings}
