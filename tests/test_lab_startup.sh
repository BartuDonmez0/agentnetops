#!/usr/bin/env bash
# Deterministic scripts/lab.sh startup checks; all external commands are mocked.
set -euo pipefail

repo="$(cd "$(dirname "$0")/.." && pwd)"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

mkdir -p "$tmp/repo/scripts" "$tmp/repo/.venv/bin" "$tmp/bin" \
  "$tmp/lab/runtime/configs" "$tmp/lab/runtime/secrets" "$tmp/lab/runtime/pki" "$tmp/state"
cp "$repo/scripts/lab.sh" "$tmp/repo/scripts/lab.sh"
touch "$tmp/lab/runtime/secrets/radius.secret"
touch "$tmp/lab/topology.clab.yml"

cat > "$tmp/bin/containerlab" <<'MOCK'
#!/usr/bin/env bash
printf 'containerlab %s\n' "$*" >> "$MOCK_LOG"
MOCK
cat > "$tmp/bin/docker" <<'MOCK'
#!/usr/bin/env bash
printf 'docker %s\n' "$*" >> "$MOCK_LOG"
MOCK
cat > "$tmp/bin/flock" <<'MOCK'
#!/usr/bin/env bash
if [[ "$1" == -w ]]; then
  : > "$MOCK_LOCK_MARKER"
  exit 0
fi
if [[ "$1" == -n && -e "$MOCK_LOCK_MARKER" ]]; then exit 1; fi
if [[ "$1" == -n ]]; then exit 0; fi
echo "unexpected flock arguments: $*" >&2
exit 2
MOCK
cat > "$tmp/bin/date" <<'MOCK'
#!/usr/bin/env bash
echo '2026-12-03T00:00:00+00:00'
MOCK
cat > "$tmp/repo/.venv/bin/agentnetops" <<'MOCK'
#!/usr/bin/env bash
[[ "$1" == check && "$2" == --wait ]]
printf 'check %s\n' "$3" >> "$MOCK_LOG"
# Fail if lab.sh released the shared lock before convergence finished.
if flock -n "$AGENTNETOPS_STATE/lab.lock" -c true; then
  echo 'shared lab lock not held during convergence' >&2
  exit 91
fi
MOCK
chmod +x "$tmp/bin/containerlab" "$tmp/bin/docker" "$tmp/bin/flock" "$tmp/bin/date" "$tmp/repo/.venv/bin/agentnetops"

export PATH="$tmp/bin:$PATH" MOCK_LOG="$tmp/log" MOCK_LOCK_MARKER="$tmp/lock-held"
export AGENTNETOPS_LAB_DIR="$tmp/lab"
export AGENTNETOPS_STATE="$tmp/state"

AGENTNETOPS_STARTUP_TIMEOUT=23 "$tmp/repo/scripts/lab.sh" up
grep -qx 'check 23' "$tmp/log"
grep -q '^containerlab deploy ' "$tmp/log"

: > "$tmp/log"
rm -f "$tmp/lock-held"
"$tmp/repo/scripts/lab.sh" up
grep -qx 'check 300' "$tmp/log"

if AGENTNETOPS_STARTUP_TIMEOUT=0 "$tmp/repo/scripts/lab.sh" status 2>/dev/null; then
  echo 'zero timeout unexpectedly accepted' >&2; exit 1
fi
if AGENTNETOPS_STARTUP_TIMEOUT=601 "$tmp/repo/scripts/lab.sh" status 2>/dev/null; then
  echo 'timeout above maximum unexpectedly accepted' >&2; exit 1
fi
if AGENTNETOPS_STARTUP_TIMEOUT=1.5 "$tmp/repo/scripts/lab.sh" status 2>/dev/null; then
  echo 'fractional timeout unexpectedly accepted' >&2; exit 1
fi

echo 'lab startup regression checks passed'
