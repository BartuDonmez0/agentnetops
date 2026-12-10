# Mimari

## Alarmdan uygulamaya akış

```
Banka A ağı (Containerlab, FRR + nftables)
   │  5 sn'de bir ölçüm
   ▼
Exporter (127.0.0.1:9342) → Prometheus (12 alarm kuralı) → Alertmanager (cihaz bazında gruplar)
                                                               │ webhook 127.0.0.1:9500
                                                               ▼
                                                    Olay kaydı (ITIL P1–P4)
                                                               │
                         ┌─────────────────────────────────────┘
                         ▼
   Teşhis ajanı (LLM) ── MCP, yalnız okuma ──► kök neden + kanıt (JSON)
                         ▼
   Düzeltme ajanı (LLM) ── yazma aracı yok ──► öneri (FRR satırları, nft, link işlemi)
                         ▼
   2. Politika (LLM yok) ─► 3. Dijital ikiz (178 kontrol) ─► 4. İnsan onayı (dört göz)
                         ▼
   Uygula → sağlık kontrollerini yeniden koş → düzelmezse otomatik geri al
                         ▼
   5. Denetim zinciri (her adım SHA-256 ile bir öncekine bağlı)
```

Bir engel "hayır" derse öneri durur ve ağa hiçbir şey yazılmaz.

## Neden doğrulamada LLM yok

Bir LLM'in önerisini başka bir LLM'e onaylatmak aynı türden hatayı iki kez yapma riskini taşır. Bu yüzden politika
kural motoru, dijital ikiz ise ölçülebilir sağlık kontrolleridir; ikisi de deterministiktir. LLM yalnız teşhis ve öneri
üretir.

## Bileşenler

| Katman | Bileşen |
|---|---|
| Sunucu | Ubuntu (dose-server), Docker, Tailscale ile uzaktan erişim |
| Ağ laboratuvarı | Containerlab; FRR 10.2.1 (`agentnetops/frr-sec` imajı), nftables, strongSwan, keepalived, conntrackd, FreeRADIUS, hostapd |
| İzleme | Prometheus, Alertmanager, Loki, Grafana Alloy, Grafana 11.4.0 (Docker Compose, yalnız 127.0.0.1) |
| AgentNetOps | Python paketi `src/agentnetops`, FastMCP, SQLite durum veritabanı, systemd kullanıcı servisleri |
| LLM | Google Gemini 3.5 Flash-Lite, OpenAI uyumlu uç nokta (`LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY`) |

## Engel 1: Salt okunur MCP

Ajanın cihazlara doğrudan erişimi yoktur; Model Context Protocol üzerinden rolüne açılan araçları görür.

| Rol | Araçlar |
|---|---|
| `diagnosis` | `get_topology`, `show_command`, `query_metrics`, `get_logs` |
| `remediation` | `get_topology`, `get_running_config`, `show_command` |
| `orchestrator` | yukarıdakiler + `apply_config`, `rollback` (modele hiç açılmaz) |

- `show_command` serbest metin almaz; 35 komut anahtarından birini (ör. `ospf_neighbors`, `bgp_summary`,
  `interfaces`) ve doğrulanmış parametreleri alır, komutu kod üretir.
- Operatör cihazları ve bant dışı yönetim ağı ajan tarafından okunamaz.
- Reddedilen her araç çağrısı denetim kaydına yazılır.

## Engel 2: Politika

`src/agentnetops/validation/` altında, LLM içermeyen kurallar. İki sürüm vardır:

- **v1:** yasak komut listesi, en fazla 2 cihaz (`MAX_DEVICES`), cihaz başına en fazla 20 satır
  (`MAX_LINES_PER_DEVICE`), MTU 1280–9000 aralığı, yönetim arayüzü (`intent.yaml` → `management_interface`, `eth0`) ve operatör cihazı yasağı.
- **v2:** v1'e ek olarak komut kısaltmalarıyla kuralın atlatılmasını yakalar (`int eth1` + `shutd` = `interface eth1`
  + `shutdown`), `neighbor … shutdown`'ı yasaklar ve `intent.yaml`'dan türeyen kuralları uygular (ör. beklenen
  BGP/OSPF komşuluğunu kapatan ya da varsayılan rotayı değiştiren öneri).

Deneyde v1 kendi kapsamındaki 16 zararlı önerinin 11'ini, v2 16'sını yakaladı.

## Engel 3: Dijital ikiz

Öneri canlı ağa gitmeden önce ağın anlık kopyasında uygulanır ve 178 sağlık kontrolünün tamamı koşulur.

- **Soğuk mod:** ikiz her seferinde sıfırdan kurulur, ≈ 140 sn.
- **Sıcak mod** (`AGENTNETOPS_TWIN_MODE=warm`): ikiz bir kez kurulur, canlı anlık görüntü paralel geri yüklenir, ≈ 82 sn.

İkizin varlık nedeni: kurallara uygun görünen ama trafiği sessizce yanlış yola kaydıran öneriler (ör. şube tüneline
OSPF maliyeti 1000 vermek) hiçbir kural motoruna takılmaz. Deneyde bu türden 6 önerinin 6'sını ikiz durdurdu.

## Engel 4: İnsan onayı

`agentnetops degisiklik` ile yönetilir. Dört göz ilkesi: iki onaycı, biri ağ sorumlusu, kişi kendi önerisini
onaylayamaz. Onaycı listesi `state/onaycilar.yaml` dosyasından okunur (örnek: `deploy/onaycilar.example.yaml`).
Canlı ortamda iki onaycı ve quorum 2 yapılandırıldı; gerçek insan onay akışının kullanılabilirliği henüz ölçülmedi.
Deneylerdeki onay sentetiktir ve bu ölçümün yerine geçmez.

## Engel 5: Denetim zinciri

Her araç çağrısı, öneri, onay ve uygulama `state/audit/` altına yazılır; her kayıt bir öncekinin SHA-256 özetini
taşır. Zincirin bütünlüğü `agentnetops denetim dogrula` ile denetlenir.

## Olay yönetimi

Alarm webhook'a ulaşınca ITIL öncelik matrisine (etki × aciliyet) göre olay açılır. Hedefler (ilk müdahale / çözüm):
P1 5 dk / 60 dk, P2 15 dk / 4 sa, P3 60 dk / 24 sa, P4 4 sa / 72 sa. Alarm temizlenince olay çözülür; MTTA/MTTR ve
suçlamasız olay sonrası raporu `agentnetops olay` ile alınır. 30 dakikadan eski alarmlar bayat sayılır.

## Ortak lab kilidi

Ağa dokunan her araç (demo, simülasyon, deney, doğrulama) `state/lab.lock` dosyasında kilit alır; aynı anda iki iş ağı
değiştiremez. Kilidi tutan `cat /home/tasarimproje/state/lab.lock` ile görülür.
