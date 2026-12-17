#!/usr/bin/env python3
"""Sunum ön kontrolü: servisler/cihazlar; isteğe bağlı sağlık ve çevrimdışı güvenlik testleri.

LLM çağrısı, arıza enjeksiyonu veya yapılandırma yazımı yapmaz.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
SERVICES = {
    'NOC': 'http://127.0.0.1:9343/',
    'Topoloji': 'http://127.0.0.1:50080/',
    'Exporter': 'http://127.0.0.1:9342/metrics',
    'Prometheus': 'http://127.0.0.1:9090/-/ready',
    'Alertmanager': 'http://127.0.0.1:9093/-/ready',
    'Grafana': 'http://127.0.0.1:3000/api/health',
    'Loki': 'http://127.0.0.1:3100/ready',
}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--health', action='store_true', help='Canlı ağ sağlık kontrollerini de çalıştır')
    parser.add_argument('--security', action='store_true',
                        help='Model çağırmadan güven sınırı regresyonlarını çalıştır')
    parser.add_argument('--json', action='store_true', help='Makinece okunur rapor')
    args = parser.parse_args()
    checks = []
    for name, url in SERVICES.items():
        try:
            with urlopen(url, timeout=3) as response:
                ok = response.status == 200
            checks.append({'name': name, 'ok': ok})
        except (URLError, OSError) as exc:
            checks.append({'name': name, 'ok': False, 'error': type(exc).__name__})
    try:
        import yaml

        topology = yaml.safe_load((ROOT / 'lab/banka/topology.clab.yml').read_text())
        expected = {f'clab-{topology["name"]}-{node}' for node in topology['topology']['nodes']}
        result = subprocess.run(['docker', 'ps', '--format', '{{.Names}}'],
                                capture_output=True, text=True, timeout=15, check=True)
        missing = sorted(expected - set(result.stdout.splitlines()))
        checks.append({'name': 'Banka cihazları', 'ok': not missing,
                       'expected': len(expected), 'running': len(expected) - len(missing), 'missing': missing})
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        checks.append({'name': 'Banka cihazları', 'ok': False, 'error': type(exc).__name__})
    if args.health:
        try:
            from agentnetops.config import load_settings
            from agentnetops.intent import Intent
            from agentnetops.netops.runner import DockerRunner
            from agentnetops.validation.checks import run_checks

            settings = load_settings()
            results = run_checks(DockerRunner(settings.lab_name), Intent.load(settings.intent_file))
            checks.append({'name': 'Ağ sağlığı', 'ok': bool(results) and all(r.ok for r in results),
                           'passed': sum(r.ok for r in results), 'total': len(results),
                           'failures': [r.name for r in results if not r.ok]})
        except Exception as exc:  # noqa: BLE001 - ön kontrol hata durumunu raporlar
            checks.append({'name': 'Ağ sağlığı', 'ok': False, 'error': type(exc).__name__})
    if args.security:
        try:
            result = subprocess.run([sys.executable, '-m', 'pytest', '-q',
                                     'tests/test_prompt_injection.py', 'tests/test_agent_tool_boundary.py',
                                     'tests/test_chat_trust_boundary.py', 'tests/test_demo_menu.py',
                                     'tests/test_agent_output_validation.py', 'tests/test_agent_parse.py',
                                     'tests/test_approval_binding.py', 'tests/test_scorer_management_v2.py',
                                     'tests/test_chat_probe.py', 'tests/test_recovery_bind_preflight.py'],
                                    cwd=ROOT, capture_output=True, text=True, timeout=90)
            checks.append({'name': 'Çevrimdışı güven sınırı regresyonu', 'ok': result.returncode == 0,
                           'summary': result.stdout[-2500:], 'scope': 'mock; Gemini davranış deneyi değildir'})
        except (OSError, subprocess.SubprocessError) as exc:
            checks.append({'name': 'Çevrimdışı güven sınırı regresyonu', 'ok': False, 'error': type(exc).__name__})
    report = {'release': 'Sunum V4 adayı', 'ok': all(c['ok'] for c in checks), 'checks': checks,
              'scope': 'Servis yanıtı ve seçilen kontroller; genel güvenlik garantisi değildir.'}
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print('AgentNetOps — Sunum V4 ön kontrolü (LLM çağrısı yok)')
        for check in checks:
            print(f'{"OK" if check["ok"] else "HATA"}: {check["name"]} — '
                  + json.dumps({k: v for k, v in check.items() if k not in {'name', 'ok'}}, ensure_ascii=False))
        print(report['scope'])
    return 0 if report['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
