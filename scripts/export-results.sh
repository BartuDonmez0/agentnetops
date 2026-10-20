#!/usr/bin/env bash
# Deney sonuçlarını ve raporları repoya kopyalar (state/ git dışıdır; results/ git'e girer).
#   scripts/export-results.sh            # tamamlanmış tüm koşular
# Çalışmakta olan bir deneyin dosyası (son 2 dk içinde yazılmış) atlanır.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STATE="${AGENTNETOPS_STATE:-/home/tasarimproje/state}"
OUT="$ROOT/results"
mkdir -p "$OUT/runs" "$OUT/raporlar"

copied=0
for f in "$STATE"/runs/*.jsonl; do
  [[ -e "$f" ]] || continue
  if [[ $(( $(date +%s) - $(stat -c %Y "$f") )) -lt 120 ]]; then
    echo "atlandı (yazılıyor): $(basename "$f")"; continue
  fi
  cp -p "$f" "$OUT/runs/"; copied=$((copied + 1))
done
cp -p /home/tasarimproje/raporlar/*.pdf "$OUT/raporlar/" 2>/dev/null || true

# Özet tabloları düz metin olarak (rich çerçevesiz)
{
  echo "# Otomatik özet ($(date '+%Y-%m-%d %H:%M'))"
  for f in "$OUT"/runs/harmful-*.jsonl; do
    echo; echo "## $(basename "$f")"
    COLUMNS=140 "$ROOT/.venv/bin/agentnetops-exp" summary "$f" 2>&1 | sed -E -e '/^[┏┓┗┛┡┩└┘━─┳╇┴ ]*$/d' -e 's/[┃│]/|/g'
  done
} > "$OUT/ozet.txt"
echo "kopyalandı: $copied dosya → $OUT"
