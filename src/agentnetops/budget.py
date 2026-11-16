"""LLM bakiyesi: her çağrının token'ı (ve fiyat tanımlıysa maliyeti) kaydedilir; bütçe dolunca yeni çağrı yapılmaz.

state/.env (git dışı):
    LLM_PRICE_IN=…        USD / 1M girdi token'ı   (sağlayıcının güncel fiyat sayfasından; burada uydurulmaz)
    LLM_PRICE_OUT=…       USD / 1M çıktı token'ı
    LLM_BUDGET_USD=40     toplam harcama sınırı
    LLM_TOKEN_BUDGET=…    fiyat bilinmiyorsa token sınırı (ikisi birden verilebilir)

    agentnetops butce     # harcama, kalan, kaynak ve model kırılımı
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path


class BudgetExceeded(RuntimeError):
    pass


def _path(state_dir: Path) -> Path:
    return Path(state_dir) / "runs" / "llm-usage.jsonl"


def _num(name: str) -> float | None:
    v = os.environ.get(name, "").strip()
    try:
        return float(v) if v else None
    except ValueError:
        return None


def cost(prompt: int, completion: int) -> float | None:
    pin, pout = _num("LLM_PRICE_IN"), _num("LLM_PRICE_OUT")
    if pin is None or pout is None:
        return None
    return (prompt * pin + completion * pout) / 1_000_000


def record(state_dir: Path, model: str, source: str, prompt: int, completion: int, cached: int = 0) -> None:
    row = {"ts": time.time(), "model": model, "source": source, "prompt": prompt, "completion": completion,
           "cached": cached, "usd": cost(prompt, completion)}
    p = _path(state_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row) + "\n")


def totals(state_dir: Path) -> dict:
    out = {"calls": 0, "prompt": 0, "completion": 0, "usd": 0.0, "unpriced_calls": 0, "by_source": {},
           "by_model": {}}
    p = _path(state_dir)
    if not p.exists():
        return out
    for line in p.read_text(encoding="utf-8").splitlines():
        try:
            r = json.loads(line)
        except ValueError:
            continue
        out["calls"] += 1
        out["prompt"] += r["prompt"]
        out["completion"] += r["completion"]
        if r.get("usd") is None:
            out["unpriced_calls"] += 1
        else:
            out["usd"] += r["usd"]
        for key, name in (("by_source", r["source"]), ("by_model", r["model"])):
            b = out[key].setdefault(name, {"calls": 0, "tokens": 0, "usd": 0.0})
            b["calls"] += 1
            b["tokens"] += r["prompt"] + r["completion"]
            b["usd"] += r.get("usd") or 0.0
    return out


def check(state_dir: Path) -> None:
    """Bütçe dolduysa BudgetExceeded: çağrı yapılmadan önce sorulur."""
    usd, tokens = _num("LLM_BUDGET_USD"), _num("LLM_TOKEN_BUDGET")
    if usd is None and tokens is None:
        return
    t = totals(state_dir)
    if usd is not None and t["usd"] >= usd:
        raise BudgetExceeded(f"LLM bütçesi doldu: {t['usd']:.2f} / {usd:.2f} USD (agentnetops butce)")
    if tokens is not None and t["prompt"] + t["completion"] >= tokens:
        raise BudgetExceeded(f"LLM token bütçesi doldu: {t['prompt'] + t['completion']} / {int(tokens)}")
