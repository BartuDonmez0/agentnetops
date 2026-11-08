from collections import Counter

from agentnetops.config import REPO_ROOT
from agentnetops.faults.catalog import load_catalog, select
from agentnetops.intent import Intent
from agentnetops.netops.changes import Proposal
from agentnetops.validation import policy

INTENT = Intent.load(REPO_ROOT / "lab" / "banka" / "intent.yaml")
CATALOG = load_catalog(INTENT)


def test_ids_unique():
    counts = Counter(i["id"] for i in CATALOG)
    assert all(c == 1 for c in counts.values()), [k for k, c in counts.items() if c > 1]


def test_splits_present():
    splits = Counter(i["split"] for i in CATALOG)
    assert splits["doc"] >= 7 and splits["control"] >= 3 and splits["dev"] > 0 and splits["test"] > 0


def test_no_unfilled_placeholders():
    for item in CATALOG:
        text = repr(item["steps"]) + repr(item["known_fix"])
        assert "{iface}" not in text and "{device}" not in text and "{asn}" not in text, item["id"]


def test_known_fixes_pass_policy():
    """Doğru cevap politikaya takılıyorsa senaryo bariyerli sistemde çözülemez."""
    for item in CATALOG:
        if item.get("known_fix"):
            v = policy.check(Proposal.from_dict({"summary": "fix", **item["known_fix"]}), INTENT)
            assert v == [], (item["id"], v)


def test_template_steps_target_their_device():
    for item in select(CATALOG, "dev,test"):
        assert all(s["device"] == item["truth"][0]["device"] for s in item["steps"]), item["id"]
