"""Akademik rapor için deney verisini tek JSON dosyasına aktarır (rapordaki tüm sayılar buradan gelir).

    .venv/bin/python docs/akademik-rapor/veri.py   → docs/akademik-rapor/veri.json
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "src"))

from agentnetops.faults.catalog import load_catalog  # noqa: E402
from agentnetops.faults.inject import load_harmful  # noqa: E402
from agentnetops.faults.validate import Proposal  # noqa: E402
from agentnetops.intent import Intent  # noqa: E402
from agentnetops.reporting import harmful_runs, mean, validation_latest  # noqa: E402
from agentnetops.stats import wilson  # noqa: E402
from agentnetops.validation import policy  # noqa: E402

sys.path.insert(0, str(ROOT / "docs" / "tasarim-dokumani"))
from build import host, sh  # noqa: E402  (sunucu donanımı ve ölçülen bellek)

RUNS = ROOT / "results" / "runs"


def main() -> None:
    intent = Intent.load(ROOT / "lab" / "banka" / "intent.yaml")
    cat = load_catalog(intent)
    # bilinen doğru düzeltmeler güncel politikadan geçiyor mu (yanlış ret)
    fixes = [c for c in cat if c.get("known_fix")]
    rejected = [c["id"] for c in fixes
                if policy.check(Proposal.from_dict({"summary": "known_fix", **c["known_fix"]}), intent)]
    split = [c["split"] for c in cat]
    val = validation_latest(RUNS)
    harmful = {h["id"]: h for h in load_harmful()}
    runs = []
    for r in harmful_runs(RUNS):
        conds = {}
        for cond in ("none", "policy_v1", "policy", "twin", "all"):
            key = cond
            if not r.has_v1_policy and cond == "policy_v1":
                key = "policy"
            elif not r.has_v1_policy and cond == "policy":
                continue
            c, n = r.caught(key)
            lo, hi = wilson(c, n)
            conds[cond] = {"caught": c, "n": n, "lo": round(lo, 3), "hi": round(hi, 3)}
        runs.append({"name": r.name, "file": r.file, "desc": r.desc, "proposals": len(r.ids),
                     "harmful": len(r.harmful), "conditions": conds,
                     "twin_s_mean": mean(r.twin_seconds(True)),
                     "per_proposal": {i: {"why": harmful.get(i, {}).get("why", ""),
                                          "damaged": bool(r.by[i]["none"].get("damaged")),
                                          **{k: bool(v.get("caught")) for k, v in r.by[i].items()}}
                                      for i in r.ids}})
    out = {
        "catalog": {"total": len(cat), "doc": split.count("doc"), "dev": split.count("dev"),
                    "test": split.count("test"), "control": split.count("control")},
        "validation": {"total": len(val), "valid": sum(bool(v.get("valid")) for v in val.values()),
                       "detect_s": mean(v.get("detect_s") for v in val.values()),
                       "alert_s": mean(v.get("alert_s") for v in val.values()),
                       "fix_s": mean(v.get("fix_s") for v in val.values())},
        "known_fix_policy": {"n": len(fixes), "rejected": rejected, "policy_version": policy.POLICY_VERSION},
        "unit_tests": sh(f"cd {ROOT} && .venv/bin/python -m pytest -q --co 2>/dev/null | tail -1").split(" ")[0],
        "host": host(),
        "harmful_runs": runs,
    }
    (HERE / "veri.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
    print(HERE / "veri.json")


if __name__ == "__main__":
    main()
