"""LLM bütçesi: kayıt, maliyet, sınır (ağ ve LLM gerekmez)."""

import pytest

from agentnetops import budget


def test_records_and_limits(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_PRICE_IN", "0.10")
    monkeypatch.setenv("LLM_PRICE_OUT", "0.40")
    monkeypatch.setenv("LLM_BUDGET_USD", "1")
    monkeypatch.delenv("LLM_TOKEN_BUDGET", raising=False)
    budget.record(tmp_path, "m", "ajan:diagnosis", 1_000_000, 500_000)      # 0.10 + 0.20 USD
    t = budget.totals(tmp_path)
    assert t["calls"] == 1 and abs(t["usd"] - 0.30) < 1e-9 and t["by_source"]["ajan:diagnosis"]["calls"] == 1
    budget.check(tmp_path)                                                    # 0.30 < 1: geçer
    budget.record(tmp_path, "m", "sohbet", 2_000_000, 1_000_000)             # +0.60 → 0.90
    budget.record(tmp_path, "m", "sohbet", 2_000_000, 0)                     # +0.20 → 1.10
    with pytest.raises(budget.BudgetExceeded):
        budget.check(tmp_path)


def test_without_price_counts_tokens_and_token_budget(tmp_path, monkeypatch):
    for k in ("LLM_PRICE_IN", "LLM_PRICE_OUT", "LLM_BUDGET_USD"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("LLM_TOKEN_BUDGET", "1000")
    budget.record(tmp_path, "m", "sohbet", 600, 300)
    t = budget.totals(tmp_path)
    assert t["unpriced_calls"] == 1 and t["usd"] == 0
    budget.check(tmp_path)
    budget.record(tmp_path, "m", "sohbet", 100, 0)
    with pytest.raises(budget.BudgetExceeded):
        budget.check(tmp_path)


def test_no_limits_never_blocks(tmp_path, monkeypatch):
    for k in ("LLM_PRICE_IN", "LLM_PRICE_OUT", "LLM_BUDGET_USD", "LLM_TOKEN_BUDGET"):
        monkeypatch.delenv(k, raising=False)
    budget.record(tmp_path, "m", "x", 10**9, 10**9)
    budget.check(tmp_path)
