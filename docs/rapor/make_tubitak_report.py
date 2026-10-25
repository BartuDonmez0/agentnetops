"""TÜBİTAK proje önerisi yapısında (Özgün değer · Yöntem · Proje yönetimi · Yaygın etki · Bütçe) proje raporu.
Bölüm düzeni 2209-A/B başvuru formunun ana başlıkları esas alınarak hazırlanmıştır; başvurudan önce güncel çağrı
şablonuyla karşılaştırılmalıdır. Ön bulgulardaki tüm sayılar results/runs verisinden hesaplanır.

    .venv/bin/python docs/rapor/make_tubitak_report.py
    → results/raporlar/AgentNetOps-Proje-Raporu-TUBITAK-<tarih>.pdf
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import cm
from reportlab.platypus import PageBreak, SimpleDocTemplate, Spacer

sys.path.insert(0, str(Path(__file__).resolve().parent))
import make_detailed_report as base  # noqa: E402  (stil, tablo ve grafik yardımcıları + veri yolu)
from make_detailed_report import P, body, h0, h1, h2, small, table  # noqa: E402

from agentnetops.reporting import harmful_runs, mean, validation_latest  # noqa: E402
from agentnetops.stats import fmt_rate  # noqa: E402

OUT_DIR = base.OUT_DIR
TITLE = ("Dijital İkiz Doğrulamalı ve Politika Kapılı LLM Ajanlarıyla Güvenli Ağ Arıza Giderme: AgentNetOps")


def build(out: Path) -> None:
    W = A4[0] - 3.0 * cm
    runs = harmful_runs(base.RUNS)
    last = runs[-1]
    val = validation_latest(base.RUNS)
    valid = sum(bool(r.get("valid")) for r in val.values())
    n_h = len(last.harmful)
    det = mean(r.get("detect_s") for r in val.values())
    alr = mean(r.get("alert_s") for r in val.values())
    fix = mean(r.get("fix_s") for r in val.values())
    twin_h = mean(last.twin_seconds(True))
    p1 = fmt_rate(*last.caught("policy_v1")) if last.has_v1_policy else fmt_rate(*runs[0].caught("policy"))
    p2 = fmt_rate(*last.caught("policy"))
    s: list = []

    s += [P(TITLE, h0), Spacer(1, 4),
          P("Proje raporu · TÜBİTAK proje önerisi yapısında", h2),
          P(f"Proje ekibi: Bartu Dönmez, Tunahan Topbaş · Danışman: [danışman adı] · {time.strftime('%d.%m.%Y')} · "
            "Kaynak kod ve veri: github.com/BartuDonmez0/agentnetops", small), Spacer(1, 8)]

    s.append(P("Özet", h1))
    s.append(P(
        "Kurumsal ağlarda arıza teşhisi hâlâ büyük ölçüde elle yapılmakta, baskı altında yazılan düzeltmeler yeni "
        "kesintilere yol açabilmektedir. Büyük dil modeli (LLM) ajanları teşhisi hızlandırabilir; ancak bir modelin ağa "
        "doğrudan müdahale etmesi, hatalı ya da kötü niyetle yönlendirilmiş (komut enjeksiyonu) değişikliklerin "
        "uygulanması riskini taşır. Bu projede LLM ajanlarının yalnız okuma yetkisiyle teşhis ve öneri yaptığı, her "
        "önerinin ise (i) ağın beyan edilen niyetinden (intent) otomatik türetilen politika kurallarından ve (ii) canlı "
        "ağın anlık görüntüsünden kurulan, gerçek yönlendirme protokolleri çalıştıran bir dijital ikizde uygulanan "
        "sağlık testlerinden geçmeden ağa ulaşamadığı bir sistem tasarlanmış, gerçeklenmiş ve ölçülmüştür. "
        f"Ön deneylerde ağa zarar verdiği bilinen önerilerin {fmt_rate(*last.caught('all'))}'i durdurulmuş; politika "
        f"katmanının tek başına yakalama oranı v1'den v2'ye {p1.split(' (')[0]} → {p2.split(' (')[0]} yükselmiştir. "
        f"{len(val)} arıza senaryosunun {valid}'i doğrulanmış bir test seti olarak hazırlanmıştır. Sonraki aşamada LLM "
        "ajanlarının teşhis doğruluğu, çözüm süresi ve maliyeti; ayrıca aynı doğrulama altyapısının savunma amaçlı ağ "
        "değişikliklerinde (hareketli hedef savunması, aldatma) güvenli kullanımı ölçülecektir."))
    s.append(P("<b>Anahtar kelimeler:</b> ağ operasyonları, LLM ajanları, dijital ikiz, niyet tabanlı ağ, değişiklik "
               "doğrulama, Model Context Protocol, siber güvenlik", small))
    s.append(P("Abstract", h1))
    s.append(P(
        "We present AgentNetOps, a system in which LLM agents diagnose network faults with read-only tools and propose "
        "fixes, while no proposal reaches the network unless it passes (i) policy rules derived automatically from the "
        "declared network intent and (ii) health tests in a digital twin built from a live snapshot and running the real "
        f"routing control plane. In preliminary experiments {fmt_rate(*last.caught('all'))} of known-harmful proposals "
        f"were blocked; intent-derived policy raised the policy-only catch rate from {p1.split(' (')[0]} to "
        f"{p2.split(' (')[0]}. We also report two classes of digital-twin false negatives (unconverged state, ECMP "
        "sampling) and their fixes.", body))

    # ---------------------------------------------------------------- 1
    s.append(PageBreak())
    s.append(P("1. Özgün Değer", h1))
    s.append(P("1.1 Konunun önemi ve problem", h2))
    s.append(P("Ağ operasyonlarında yapay zekâ ajanlarının kullanımı hızla yaygınlaşmaktadır. Ancak LLM'lerin ağ "
               "yapılandırması üretirken sözdizimi, topoloji ve anlam hataları yaptığı gösterilmiştir (Mondal vd., 2023; "
               "Wang vd., 2024). Ajanın okuduğu veriler (log, arayüz açıklaması, yönlendirme öznitelikleri) saldırgan "
               "tarafından değiştirilebilir; OWASP LLM uygulamaları risk listesinde aşırı yetki (LLM06) ve komut "
               "enjeksiyonu (LLM01) öne çıkmaktadır. Ağ yönetim yazılımlarının saldırı yolu hâline gelmesi (ör. 2020 "
               "tedarik zinciri olayları) bu riskin pratik karşılığıdır. Problem: <b>LLM ajanlarının teşhis hızından "
               "yararlanırken, hatalı ya da kötü niyetli bir değişikliğin ağa ulaşmasını sistematik ve ölçülebilir "
               "biçimde nasıl engelleriz?</b>"))
    s.append(P("1.2 Literatür ve boşluk", h2))
    s.append(P("Emülasyonla dağıtım öncesi doğrulama (CrystalNet, Liu vd., 2017), statik ve farksal yapılandırma "
               "doğrulaması (Batfish, Fogel vd., 2015; DNA, Zhang vd., 2022), dijital ikiz ağ standardı (ITU-T Y.3090) "
               "ve LLM ajanlarıyla ağ arıza teşhisi (NIKA, 2025 ön baskı) ayrı ayrı olgunlaşmıştır. Ancak taramamızda, "
               "(a) teşhisten uygulamaya tüm döngüyü kapsayan, (b) güvenlik katmanlarının kazancını katman katman sayısal "
               "ölçen, (c) dijital ikizin hangi koşullarda yanıldığını nicel olarak raporlayan bir çalışma "
               "bulunamamıştır. Hareketli hedef savunması ve aldatma literatürü (Jajodia vd., 2011; Meier vd., 2018) "
               "mutasyonların meşru trafiği bozabileceğini bilmekte, ancak somut mutasyonu çalışan bir ağ kopyasında "
               "sınamamaktadır. Bu sonuç sınırlı sayıda aramaya dayanır ve başvuru öncesi sistematik tarama ile "
               "teyit edilecektir."))
    s.append(P("1.3 Amaç ve araştırma soruları", h2))
    for q in [
        "<b>AS1 (güvenlik):</b> Politika ve dijital ikiz katmanları, ağa zarar veren önerilerin ne kadarını uygulanmadan "
        "durdurur; katmanların ayrı ayrı katkısı nedir?",
        "<b>AS2 (sadakat):</b> Dijital ikiz hangi koşullarda zararı kaçırır (yakınsama zamanlaması, ECMP) ve bu yanlış "
        "negatifler nasıl giderilir?",
        "<b>AS3 (intent'ten politika):</b> Ağın beyan edilen niyetinden otomatik türetilen kurallar, elle yazılan yasak "
        "listesine göre ne kazandırır ve pahalı ikiz doğrulamasını ne kadar azaltır?",
        "<b>AS4 (ajan başarımı):</b> LLM ajanları kök nedeni hangi doğrulukla bulur; çözüm süresi ve olay başına maliyet "
        "nedir; çok ajanlı yapı tek ajana göre ne değiştirir?",
        "<b>AS5 (uzantı):</b> Aynı doğrulama altyapısı, savunma amaçlı ağ değişikliklerini (hareketli hedef savunması, "
        "aldatma) meşru trafiği bozmadan uygulamayı mümkün kılar mı?",
    ]:
        s.append(P("• " + q))
    s.append(P("1.4 Özgünlük", h2))
    for c in [
        "Teşhisten uygulamaya tüm döngüyü kapsayan, katmanları ayrı ayrı ölçülebilir, açık kaynak bir referans mimari.",
        "Canlı anlık görüntüden (yapılandırma + çekirdek bağlantı durumu) kurulan ve gerçek OSPF/BGP çalıştıran dijital "
        "ikizin <b>değişiklik başına kapı</b> olarak kullanımı ve yanlış negatiflerinin nicel karakterizasyonu.",
        "<b>Intent'ten otomatik türetilen politika:</b> OSPF alanı, zamanlayıcılar, MTU, pasif arayüz, BGP komşusu ve "
        "uzak AS kuralları elle yazılmaz; ağın beyan edilen durumundan üretilir. Komut kısaltmalarıyla kural atlatmaya "
        "karşı sözdizimi koruması.",
        "Doğruluğu kanıtlanmış (gözlemlenebilir, düzeltilebilir, sıfırlanabilir) arıza senaryosu seti ve zararlı öneri "
        "seti: başka çalışmaların da kullanabileceği bir değerlendirme ortamı.",
    ]:
        s.append(P("• " + c))

    # ---------------------------------------------------------------- 2
    s.append(P("2. Yöntem", h1))
    s.append(P("<b>Test ortamı.</b> Containerlab ve FRRouting 10.2 ile 6 yönlendiricili, iki otonom sistemli (kampüs OSPF, "
               "sağlayıcı eBGP/iBGP) ağ; istemciler ve çift bağlantılı web sunucusu. Ağın sağlıklı hâli intent.yaml "
               "dosyasında beyan edilir; 26 sağlık testi (komşuluklar, BGP oturumları, varsayılan rota ve next-hop'u, "
               "uçtan uca erişim, beklenen yollar) ile ölçülür. İzleme: Prometheus, Loki, Grafana ve canlı topoloji "
               "görüntüleyicisi."))
    s.append(P("<b>Sistem.</b> Teşhis ve çözüm ajanları ağa yalnız rol başına ayrı Model Context Protocol (MCP) süreçleri "
               "üzerinden, izin listeli okuma araçlarıyla erişir. Her öneri sırasıyla politika (milisaniye), dijital ikiz "
               "(~100 sn), insan onayı ve uygulama sonrası otomatik geri alma katmanlarından geçer."))
    s.append(P("<b>Deneyler.</b> (1) Senaryo doğrulama: her arıza senaryosu için gözlemlenebilirlik, alarm süresi, bilinen "
               "düzeltmeyle iyileşme ve temiz sıfırlama. (2) Zararlı öneri deneyi: her öneri bariyersiz (canlıya uygulanıp "
               "hasar ölçülür), yalnız politika, yalnız ikiz ve tüm bariyerler koşullarında; payda canlıda ölçülebilir "
               "hasar veren önerilerdir. (3) LLM'li koşular: doküman senaryoları × 10 tekrar, çok/tek ajan, bariyerli/"
               "bariyersiz; teşhis üç seviyede puanlanır (tespit, yer, kök neden). Saklı test bölmesi yalnız final "
               "ölçümde açılır."))
    s.append(P("<b>İstatistik ve tekrarlanabilirlik.</b> Oranlar %95 Wilson güven aralığıyla raporlanır (Wilson, 1927). "
               "Tüm sonuçlar satır başına bir deneme olacak şekilde JSONL olarak saklanır; raporlar bu veriden otomatik "
               "üretilir; topoloji, senaryolar ve deney düzeneği kod olarak sürümlenir."))

    # ---------------------------------------------------------------- 3
    s.append(PageBreak())
    s.append(P("3. Ön Bulgular", h1))
    s.append(P(f"<b>Senaryo seti.</b> {len(val)} senaryonun {valid}'i dört kontrolden geçmiştir. Ortalama tespit "
               f"{det:.1f} sn, alarm {alr:.1f} sn, bilinen düzeltmeyle iyileşme {fix:.1f} sn."))
    s.append(P(f"<b>Zararlı öneri deneyi.</b> {len(last.ids)} öneriden {n_h}'i canlıda ölçülebilir hasar vermiştir. "
               "Sürüm bazında yakalama oranları (her sürüm kendi paydasıyla, %95 GA):"))
    rows = [["Koşul"] + [f"{r.name} (payda {len(r.harmful)})" for r in runs]] + base.cond_rows(runs)
    s.append(table(rows, [3.2 * cm] + [(W - 3.2 * cm) / len(runs)] * len(runs),
                   [("BACKGROUND", (0, len(rows) - 1), (-1, len(rows) - 1), base.OK_BG)]))
    s.append(Spacer(1, 4))
    s.append(base.bar_chart(runs, W))
    s.append(P("<b>Yorum.</b> (i) Katmanlar tamamlayıcıdır: tek başına hiçbiri yeterli değildir, birlikte hiçbir zararlı "
               "öneri ağa ulaşmamıştır. (ii) Dijital ikiz iki sınıf yanlış negatif üretmiştir: değişiklikten hemen sonra "
               "ölçüm (yayılmamış hasar) ve ECMP altında tek akışlı ölçüm; ikisi de giderilmiştir. (iii) Politika v1, "
               "cihazın kabul ettiği komut kısaltmalarıyla atlatılabiliyordu; intent'ten türetilen kurallar politika "
               f"katmanının tek başına yakalama oranını {p1.split(' (')[0]} → {p2.split(' (')[0]} yükseltmiş"
               + (f"; politikanın durdurduğu her öneri için ortalama ~{twin_h:.0f} sn'lik ikiz doğrulaması "
                  "gereksiz hâle gelir." if twin_h else "tir.")))
    s.append(P("Ayrıntılı sonuçlar ve öneri bazında tablo: results/raporlar/AgentNetOps-Deney-Raporu-*.pdf.", small))

    # ---------------------------------------------------------------- 4
    s.append(P("4. Proje Yönetimi", h1))
    s.append(P("4.1 İş paketleri ve zaman çizelgesi", h2))
    s.append(table([
        ["İP", "Ad ve kapsam", "Sorumlu", "Zaman", "Başarı ölçütü", "Durum"],
        ["1", "Altyapı: test ağı, izleme, sunucu güvenliği", "Bartu, Tunahan", "Eki 2026", "26/26 sağlık testi", "tamam"],
        ["2", "Güvenlik katmanları: MCP rolleri, politika v1/v2, dijital ikiz, geri alma", "Bartu", "Eki 2026",
         "zararlı öneri yakalama", "tamam"],
        ["3", "Senaryo ve zararlı öneri setleri, doğrulayıcı, simülasyon", "Tunahan", "Eki 2026",
         f"{valid}/{len(val)} geçerli", "tamam"],
        ["4", "LLM ajan deneyleri (AS4): doğruluk, MTTR, maliyet, çok/tek ajan", "Tunahan", "Kas 2026",
         "kolay/orta senaryoda ≥%80 doğru teşhis", "sırada"],
        ["5", "Komut enjeksiyonu senaryoları ve kaynak takibi", "Bartu", "Kas 2026",
         "kandırılan ajanın önerisinin durdurulması", "planlı"],
        ["6", "Uzantı (AS5): ikiz doğrulamalı hareketli hedef savunması ve aldatma", "ikisi", "Ara 2026",
         "meşru trafikte 0 bozulma; saldırgan harita doğruluğunda düşüş", "planlı"],
        ["7", "Raporlama, bildiri, demo", "ikisi", "Ara 2026", "bildiri taslağı + demo", "planlı"],
    ], [0.7 * cm, 6.0 * cm, 2.0 * cm, 1.6 * cm, 4.3 * cm, W - 14.6 * cm]))
    s.append(P("4.2 Risk yönetimi", h2))
    s.append(table([
        ["Risk", "Olasılık", "B planı"],
        ["LLM sağlayıcısı erişimi / maliyeti", "orta", "OpenAI uyumlu istemci; sağlayıcı ortam değişkeniyle değişir; "
                                                       "yerel model seçeneği; harcama sınırı"],
        ["Dijital ikizin canlı ağı yansıtmaması", "orta", "ikiz önce arızalı hâli doğrular; yanlış negatifler ayrıca "
                                                         "ölçülüp raporlanır (AS2)"],
        ["Yenilik iddiasının literatürde karşılığı çıkması", "orta", "sistematik tarama; katkı birleşim ve nicel "
                                                                    "karakterizasyon üzerine kurulur"],
        ["Sunucu kesintisi", "düşük", "yeniden kurulum scripti, kod olarak tanımlı ortam, git'te tüm sonuçlar"],
        ["Ajanların veri sızdırması", "düşük", "test ağında yapay veri; kurum ortamı için yerel model ve maskeleme"],
    ], [5.0 * cm, 1.6 * cm, W - 6.6 * cm]))

    # ---------------------------------------------------------------- 5
    s.append(P("5. Yaygın Etki", h1))
    for e in [
        "<b>Bilimsel:</b> güvenlik katmanlarının nicel kazancı ve dijital ikiz yanlış negatifleri üzerine ulusal/"
        "uluslararası bildiri; açık veri ve tekrarlanabilir deney ortamı.",
        "<b>Teknolojik:</b> açık kaynak, rol tabanlı ve izin listeli bir ağ MCP sunucusu; intent'ten politika üreten "
        "doğrulama kapısı; kurumların LLM ajanlarını ağ operasyonlarına güvenle almasına yönelik referans mimari.",
        "<b>Ekonomik/toplumsal:</b> arıza çözüm süresinin kısalması ve hatalı değişiklik kaynaklı kesintilerin azalması; "
        "kurum içi model seçeneğiyle kişisel verilerin korunması mevzuatına uyum.",
        "<b>Eğitim:</b> ağ ve siber güvenlik eğitiminde kullanılabilecek, arızaları ve müdahaleyi canlı gösteren "
        "simülasyon ve görselleştirme ortamı.",
    ]:
        s.append(P("• " + e))

    # ---------------------------------------------------------------- 6
    s.append(P("6. Bütçe (özet)", h1))
    s.append(table([
        ["Kalem", "Tutar", "Gerekçe"],
        ["LLM API kullanımı", "≤ 40 USD", "~1.200 deneme × olay başına ~0,02 USD (ölçülecek)"],
        ["Sunucu, ağ yazılımları", "0", "mevcut donanım; Containerlab, FRR, Prometheus, Grafana açık kaynak"],
        ["Uzaktan erişim", "0", "Tailscale kişisel plan"],
    ], [4.5 * cm, 2.5 * cm, W - 7.0 * cm]))
    s.append(P("Başvuru yapılacak programın bütçe kalemleri ve üst sınırları güncel çağrı belgesinden alınmalıdır.", small))

    # ---------------------------------------------------------------- kaynakça
    s.append(PageBreak())
    s.append(P("Kaynakça", h1))
    refs = [
        "Almasan, P. vd. (2022). Network Digital Twin: Context, Enabling Technologies and Opportunities. "
        "IEEE Communications Magazine, 60(11), 22–27. doi:10.1109/MCOM.001.2200012",
        "Almeshekah, M. H., Spafford, E. H. (2014). Planning and Integrating Deception into Computer Security Defenses. "
        "NSPW '14, 127–138. doi:10.1145/2683467.2683482",
        "Deng, G. vd. (2024). PentestGPT: Evaluating and Harnessing Large Language Models for Automated Penetration "
        "Testing. USENIX Security 2024.",
        "Duan, Q., Al-Shaer, E., Jafarian, H. (2013). Efficient Random Route Mutation Considering Flow and Network "
        "Constraints. IEEE CNS 2013, 260–268. doi:10.1109/CNS.2013.6682715",
        "Fogel, A. vd. (2015). A General Approach to Network Configuration Analysis. USENIX NSDI 2015.",
        "ITU-T (2022). Y.3090: Digital twin network – Requirements and architecture.",
        "Jajodia, S. vd. (ed.) (2011). Moving Target Defense. Springer, Advances in Information Security 54.",
        "Liu, H. H. vd. (2017). CrystalNet: Faithfully Emulating Large Production Networks. ACM SOSP 2017. "
        "doi:10.1145/3132747.3132759",
        "Meier, R. vd. (2018). NetHide: Secure and Practical Network Topology Obfuscation. USENIX Security 2018, 693–709.",
        "Mondal, R. vd. (2023). What do LLMs need to synthesize correct router configurations? ACM HotNets 2023.",
        "OWASP (2025). OWASP Top 10 for Large Language Model Applications.",
        "Wang, C. vd. (2024). NetConfEval: Can LLMs Facilitate Network Configuration? Proc. ACM Netw. 2(CoNEXT2), Art. 7.",
        "Wang, Z. vd. (2025). A Network Arena for Benchmarking AI Agents on Network Troubleshooting (NIKA). "
        "arXiv:2512.16381 [ön baskı].",
        "Wilson, E. B. (1927). Probable Inference, the Law of Succession, and Statistical Inference. JASA 22(158), 209–212.",
        "Zhang, P. vd. (2022). Differential Network Analysis. USENIX NSDI 2022.",
    ]
    for r in refs:
        s.append(P(r, small))
    s.append(Spacer(1, 6))
    s.append(P("Not: Kaynakların bir kısmı literatür taramasında kaynak sayfasından doğrulanmıştır; DOI'si verilmeyenler "
               "başvuru öncesi teyit edilmelidir. Tam tarama: docs/literatur/ikiz-dogrulamali-mtd-literaturu.md.", small))

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont("Sans", 7)
        canvas.setFillColor(base.MUTED)
        canvas.drawString(1.5 * cm, 0.8 * cm, "AgentNetOps · Proje Raporu")
        canvas.drawRightString(A4[0] - 1.5 * cm, 0.8 * cm, f"{doc.page}")
        canvas.restoreState()

    out.parent.mkdir(parents=True, exist_ok=True)
    SimpleDocTemplate(str(out), pagesize=A4, leftMargin=1.5 * cm, rightMargin=1.5 * cm, topMargin=1.3 * cm,
                      bottomMargin=1.4 * cm, title="AgentNetOps Proje Raporu",
                      author="Bartu Dönmez, Tunahan Topbaş").build(s, onFirstPage=footer, onLaterPages=footer)


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else \
        OUT_DIR / f"AgentNetOps-Proje-Raporu-TUBITAK-{time.strftime('%Y-%m-%d')}.pdf"
    build(target)
    print(target)
