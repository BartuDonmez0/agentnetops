"""Tasarım dokümanı v3: şablondaki {{token}}'ları deney verisi ve sunucu ölçümüyle doldurur, şekilleri üretir,
Markdown ve PDF yazar. Elle yazılmış sonuç sayısı yoktur.

    .venv/bin/python docs/tasarim-dokumani/build.py
    → docs/tasarim-dokumani/tasarim-dokumani.md, AgentNetOps-Tasarim-Dokumani-v3.pdf
    → docs/RAPOR-REHBERI.md, results/raporlar/AgentNetOps-Devir-Raporu-Tunahan.pdf (aynı tokenlarla)
    → results/raporlar/AgentNetOps-Ozet-Raporu.pdf (3–4 sayfalık özet: kapsam, testler, akademik ve yenilikçi yön)

Tasarım dokümanı v3 ve özet rapor şablonları Ekim–Kasım dönemine ait tarihsel metinlerdir; eski laba özgü
sayıları şablonda sabittir. Tokenlar güncel ağdan (Banka A) ölçülür.
"""

from __future__ import annotations

import datetime as dt
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "docs" / "rapor"))

import md2pdf  # noqa: E402
import sekiller  # noqa: E402

from agentnetops.faults.catalog import load_catalog  # noqa: E402
from agentnetops.faults.inject import load_harmful  # noqa: E402
from agentnetops.intent import Intent  # noqa: E402
from agentnetops.reporting import harmful_runs, mean, validation_latest  # noqa: E402
from agentnetops.stats import fmt_rate  # noqa: E402
from agentnetops.validation.checks import planned_checks  # noqa: E402

RUNS = ROOT / "results" / "runs"
AYLAR = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım",
         "Aralık"]


def sh(cmd: str) -> str:
    try:
        return subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=30).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def gb(n_bytes: float) -> str:
    return f"{n_bytes / 1024 ** 3:.1f} GB".replace(".", ",")


def mb(n: float) -> str:
    return f"~{round(n)} MB"


def docker_mem(pattern: str) -> float:
    """docker stats'tan ad deseniyle eşleşen container'ların bellek toplamı (MB)."""
    total = 0.0
    for line in sh("docker stats --no-stream --format '{{.Name}} {{.MemUsage}}'").splitlines():
        name, _, usage = line.partition(" ")
        if not re.search(pattern, name):
            continue
        m = re.match(r"([\d.]+)\s*([KMG]i?B)", usage)
        if m:
            total += float(m.group(1)) * {"K": 1 / 1024, "M": 1, "G": 1024}[m.group(2)[0]]
    return total


def py_mem() -> float:
    out = sh("ps -eo rss,args | grep -E 'agentnetops|webhook|exporter|viewer' | grep -v grep")
    return sum(int(line.split()[0]) for line in out.splitlines() if line.split()[0].isdigit()) / 1024


def host() -> dict:
    cpu = sh("lscpu | sed -n 's/^Model name: *//p'") or platform.processor()
    threads = os.cpu_count() or 0
    ram = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    disk = shutil.disk_usage("/").total
    osname = sh(". /etc/os-release && echo $PRETTY_NAME") or platform.platform()
    used = sh("free -b | awk '/^Mem:/{print $3}'")
    return {
        "cpu": f"{cpu} ({threads} iş parçacığı)",
        "ram": gb(ram).replace(",0 ", " "),
        "disk": f"{round(disk / 1e9)} GB",
        "os": osname,
        "mem_routers": mb(docker_mem(r"^clab-banka-")) + " (Banka A)",
        "mem_mon": mb(docker_mem(r"prometheus|grafana|loki|alloy|alertmanager")),
        "mem_py": mb(py_mem()),
        "mem_total": gb(float(used)) if used.isdigit() else "–",
    }


def versions_table(runs) -> str:
    head = "| Sürüm | Değişiklik | Öneri / zararlı | Bariyer yok | Politika v1 | Politika v2 | Dijital ikiz | Tümü |"
    rows = [head, "|---|---|---|---|---|---|---|---|"]
    for r in runs:
        def cell(cond, r=r):
            if cond == "policy_v1":
                cond = "policy_v1" if r.has_v1_policy else "policy"
            elif cond == "policy" and not r.has_v1_policy:
                return "–"
            return fmt_rate(*r.caught(cond))
        rows.append(f"| {r.name} | {r.desc} | {len(r.ids)} / {len(r.harmful)} | {cell('none')} | "
                    f"{cell('policy_v1')} | {cell('policy')} | {cell('twin')} | {cell('all')} |")
    return "\n".join(rows)


def tokens() -> dict:
    today = dt.date.today()
    intent = Intent.load(ROOT / "lab" / "banka" / "intent.yaml")
    cat = load_catalog(intent)
    split = [c["split"] for c in cat]
    runs = harmful_runs(RUNS)
    last = runs[-1] if runs else None
    val = validation_latest(RUNS)
    n_tests = sh(f"cd {ROOT} && .venv/bin/python -m pytest -q --co 2>/dev/null | tail -1").split(" ")[0]

    def rate(cond):
        if not last:
            return "–"
        if cond == "policy_v1" and not last.has_v1_policy:
            cond = "policy"
        return fmt_rate(*last.caught(cond))

    def sec(x):
        return f"{x:.1f}".replace(".", ",") if x else "–"

    run_in, run_out = 0.040 * 0.33, 0.004 * 1.32
    cost_run = run_in + run_out
    t = {
        "tarih": f"{today.day} {AYLAR[today.month - 1]} {today.year}",
        "n_scen": len(cat), "n_doc": split.count("doc"), "n_ctrl": split.count("control"),
        "n_tpl": split.count("dev") + split.count("test"), "n_test": split.count("test"),
        "n_props": len(load_harmful()),
        "n_checks": planned_checks(intent), "n_tests": n_tests or "–",
        "n_valid": sum(bool(r.get("valid")) for r in val.values()),
        "det": sec(mean(r.get("detect_s") for r in val.values())),
        "alr": sec(mean(r.get("alert_s") for r in val.values())),
        "fix": sec(mean(r.get("fix_s") for r in val.values())),
        "run_name": f"{last.name}, {len(last.harmful)} zararlı öneri" if last else "–",
        "n_harm": len(last.harmful) if last else "–",
        "rate_all": rate("all"), "rate_p1": rate("policy_v1"),
        "rate_p2": rate("policy") if last and last.has_v1_policy else "–",
        "rate_twin": rate("twin"),
        "twin_s": sec(mean(last.twin_seconds(True))) if last else "–",
        "cost_run": f"{cost_run:.4f}".replace(".", ","),
        "cost_total": f"{cost_run * 1160:.0f}",
        "tbl_versions": versions_table(runs),
    }
    t.update(host())
    return t


def render(template: Path, t: dict) -> str:
    src = template.read_text()
    missing = sorted(set(re.findall(r"\{\{(\w+)\}\}", src)) - set(t))
    if missing:
        raise SystemExit(f"{template.name}: doldurulmamış token: {missing}")
    return re.sub(r"\{\{(\w+)\}\}", lambda m: str(t[m.group(1)]), src)


def main() -> None:
    sekiller.main()
    t = tokens()
    md = render(HERE / "tasarim-dokumani.sablon.md", t)
    (HERE / "tasarim-dokumani.md").write_text(md)
    out = HERE / "AgentNetOps-Tasarim-Dokumani-v3.pdf"
    md2pdf.convert(md, HERE, out, title="AgentNetOps Proje Dokümanı v3",
                   header=f"AgentNetOps · Proje Dokümanı v3 · {t['tarih']}")
    print(out)
    docs = ROOT / "docs"
    md = render(docs / "RAPOR-REHBERI.sablon.md", t)
    (docs / "RAPOR-REHBERI.md").write_text(md)
    out = ROOT / "results" / "raporlar" / "AgentNetOps-Devir-Raporu-Tunahan.pdf"
    md2pdf.convert(md, docs, out, title="AgentNetOps devir ve rapor rehberi",
                   header=f"AgentNetOps · Tunahan için devir rehberi · {t['tarih']}")
    print(out)
    md = render(HERE / "ozet-raporu.sablon.md", t)
    out = ROOT / "results" / "raporlar" / "AgentNetOps-Ozet-Raporu.pdf"
    md2pdf.convert(md, HERE, out, title="AgentNetOps Proje Özet Raporu",
                   header=f"AgentNetOps · Proje özet raporu · {t['tarih']}")
    print(out)


if __name__ == "__main__":
    main()
