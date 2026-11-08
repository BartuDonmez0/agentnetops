#!/usr/bin/env bash
# Sistemin tek bakışta durumu; ekipteki herkes çalıştırabilir (systemd birimleri bartu kullanıcısında olsa bile).
#   scripts/durum.sh
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STATE="${AGENTNETOPS_STATE:-/home/tasarimproje/state}"
cd "$ROOT"
ok() { printf '  \033[32m✓\033[0m %s\n' "$1"; }
no() { printf '  \033[31m✗\033[0m %s\n' "$1"; }
port() { curl -s -o /dev/null -m 3 "http://127.0.0.1:$1$2" && ok "$3 (127.0.0.1:$1)" || no "$3 (127.0.0.1:$1) yanıt vermiyor"; }

echo "Servisler"
port 9342 /metrics  "exporter"
port 9343 /         "operasyon konsolu"
port 50080 /        "containerlab graph"
port 9090 /-/ready  "Prometheus"
port 9093 /-/ready  "Alertmanager"
port 3000 /api/health "Grafana"
port 3100 /ready    "Loki"
pgrep -f "agentnetops listen" >/dev/null && ok "webhook dinleyici" || no "webhook dinleyici çalışmıyor"

echo "Test ağı"
n=$(docker ps --format '{{.Names}}' | grep '^clab-banka-' | grep -vc '^clab-banka-twin-' || true)
t=$(docker ps --format '{{.Names}}' | grep -c '^clab-banka-twin-' || true)
want=$(grep -c '^    [a-z0-9-]*:$' "$ROOT/lab/banka/topology.clab.yml" 2>/dev/null)
want=$((want - 1))   # "linux:" (kinds) düğüm değil
[ "$n" -ge "$want" ] && ok "$n container (banka topolojisi)" || no "yalnız $n/$want container: scripts/lab.sh reset"
[ "$t" -gt 0 ] && printf '  \033[33m!\033[0m dijital ikiz ayakta (%s container): bir öneri doğrulanıyor\n' "$t"
age=$(python3 -c "import json,time;print(round(time.time()-json.load(open('$STATE/topology.json'))['ts']))" 2>/dev/null)
s=$(python3 -c "import json;d=json.load(open('$STATE/topology.json'))['summary'];print(f\"link {d['links_up']}/{d['links_total']}, yol {d['paths_ok']}/{d['paths_total']}, erişim {d['probes_ok']}/{d['probes_total']}\", 'SAĞLIKLI' if d['healthy'] else 'ARIZALI')" 2>/dev/null)
[ -n "$age" ] && [ "$age" -lt 30 ] && ok "topology.json güncel ($age sn): $s" || no "topology.json eski ya da yok"

echo "Kilit / deney"
# Kilit dosyası son sahibini tutar; kilidin gerçekten tutulup tutulmadığını flock ile dene
if flock -n "$STATE/lab.lock" true 2>/dev/null; then ok "test ağı serbest (son kullanan: $(tail -n1 "$STATE/lab.lock" 2>/dev/null | cut -c1-80))"
else printf '  \033[33m!\033[0m test ağı kullanımda: %s — ağa yalnız show komutlarıyla bak\n' "$(tail -n1 "$STATE/lab.lock" | cut -c1-100)"; fi
tmux ls 2>/dev/null | grep -E '^ano-exp|^ano-sim' | sed 's/^/  tmux: /'

echo "Son olaylar"
tail -n 3 "$STATE/runs/events.jsonl" 2>/dev/null | python3 -c "
import json,sys,time
for l in sys.stdin:
    e=json.loads(l); print('  ', time.strftime('%d.%m %H:%M:%S', time.localtime(e['ts'])), e.get('source'), e.get('ref'), e.get('stage'), (e.get('detail') or '')[:70])"
