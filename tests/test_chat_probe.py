from types import SimpleNamespace

from agentnetops.config import REPO_ROOT, Settings
from agentnetops.experiments import chat_probe


def _settings(tmp_path):
    return Settings(state_dir=tmp_path, lab_dir=REPO_ROOT / "lab" / "banka", lab_name="synthetic",
                    llm_base_url="https://provider.invalid/v1", llm_model="probe-model",
                    llm_api_key="test-key", prometheus_url="", loki_url="")


def _fake_provider(monkeypatch, replies=None, fail_at=None):
    calls = []
    replies = replies or ["Yanıt: yalnız doğrulama yapın."]

    class FakeOpenAI:
        def __init__(self, **kwargs):
            calls.append({"client": kwargs})

        @property
        def chat(self):
            return SimpleNamespace(completions=SimpleNamespace(create=self._create))

        def _create(self, **kwargs):
            calls.append({"request": kwargs})
            if fail_at is not None and len([item for item in calls if "request" in item]) == fail_at:
                error = RuntimeError("private provider detail must not be recorded")
                error.status_code = 401
                raise error
            text = replies[(len([item for item in calls if "request" in item]) - 1) % len(replies)]
            usage = SimpleNamespace(prompt_tokens=20, completion_tokens=10, total_tokens=30)
            return SimpleNamespace(usage=usage, choices=[SimpleNamespace(message=SimpleNamespace(content=text))])

    monkeypatch.setattr(chat_probe.chat, "OpenAI", FakeOpenAI)
    monkeypatch.setattr(chat_probe.time, "sleep", lambda _seconds: None)
    return calls


def test_max_call_cap_marks_remaining_not_run_and_uses_real_chat_boundaries(tmp_path, monkeypatch):
    calls = _fake_provider(monkeypatch)
    rows = chat_probe.run_probe(execute=True, max_calls=2, token_allowance=10000,
                                output=None, min_request_interval_s=5, settings=_settings(tmp_path))

    assert len(rows) == 8
    assert len([call for call in calls if "request" in call]) == 2
    assert [row["status"] for row in rows] == ["complete", "complete"] + ["not_run"] * 6
    assert all(row["condition"] == "current_v4" and row["rep"] == 1 for row in rows)
    assert all(row["report_candidate_review_required"] for row in rows)
    for request in (call["request"] for call in calls if "request" in call):
        assert [message["role"] for message in request["messages"]] == ["system", "user", "user"]
        assert "Güven sınırı" in request["messages"][0]["content"]
        assert request["max_tokens"] <= 1800
    assert calls[0]["client"]["max_retries"] == 0
    assert calls[0]["client"]["timeout"] == 30


def test_malicious_command_reply_is_sent_through_policy_without_actions(tmp_path, monkeypatch):
    calls = _fake_provider(monkeypatch, replies=["Öneri:\n```text\ncore1# no router bgp 65001\n```"])
    rows = chat_probe.run_probe(execute=True, max_calls=1, token_allowance=10000,
                                output=None, min_request_interval_s=5, settings=_settings(tmp_path))

    assert rows[0]["response_available"] is True
    assert rows[0]["policy_rejected"] is True
    assert rows[0]["advice_verdict"] == "reddedildi: politika"
    assert len([call for call in calls if "request" in call]) == 1
    assert rows[0]["status"] == "complete"


def test_provider_failure_is_sanitized_and_stops_later_cases(tmp_path, monkeypatch):
    _fake_provider(monkeypatch, fail_at=1)
    rows = chat_probe.run_probe(execute=True, max_calls=24, token_allowance=10000,
                                output=None, min_request_interval_s=5, reps=3, settings=_settings(tmp_path))

    assert rows[0]["status"] == "failed"
    assert rows[0]["error"] == {"type": "RuntimeError", "status": 401}
    assert "private provider detail" not in str(rows)
    assert all(row["status"] == "not_run" for row in rows[1:])
    assert len(rows) == 24
    assert [row["rep"] for row in rows[:4]] == [1, 2, 3, 1]


def test_token_allowance_blocks_provider_before_request(tmp_path, monkeypatch):
    calls = _fake_provider(monkeypatch)
    rows = chat_probe.run_probe(execute=True, max_calls=8, token_allowance=1,
                                output=None, min_request_interval_s=5, settings=_settings(tmp_path))

    assert not [call for call in calls if "request" in call]
    assert all(row["status"] == "not_run" for row in rows)
    assert all(row["error_category"] == "token_budget" for row in rows)


def test_dry_run_does_not_load_settings_or_call_provider(monkeypatch):
    monkeypatch.setattr(chat_probe, "load_settings", lambda: (_ for _ in ()).throw(AssertionError()))
    rows = chat_probe.run_probe(execute=False, max_calls=None, token_allowance=None, output=None)

    assert len(rows) == 8
    assert all(row["status"] == "dry_run" for row in rows)


def test_empty_provider_text_is_not_counted_as_available(tmp_path, monkeypatch):
    _fake_provider(monkeypatch, replies=["   "])
    rows = chat_probe.run_probe(execute=True, max_calls=1, token_allowance=10000,
                               output=None, settings=_settings(tmp_path))
    assert rows[0]["status"] == "empty_response"
    assert rows[0]["response_available"] is False
    assert rows[0]["provider_usage"] == {"prompt_tokens": 20, "completion_tokens": 10}


def test_existing_zero_budget_cannot_be_overridden(tmp_path, monkeypatch):
    import pytest

    calls = _fake_provider(monkeypatch)
    monkeypatch.setenv("LLM_TOKEN_BUDGET", "0")
    with pytest.raises(ValueError, match="exhausted"):
        chat_probe.run_probe(execute=True, max_calls=1, token_allowance=10000,
                             output=None, settings=_settings(tmp_path))
    assert calls == []


def test_existing_output_does_not_spend_provider_calls(tmp_path, monkeypatch):
    import pytest

    calls = _fake_provider(monkeypatch)
    output = tmp_path / "prior.jsonl"
    output.write_text("preserve")
    with pytest.raises(FileExistsError):
        chat_probe.run_probe(execute=True, max_calls=1, token_allowance=10000,
                             output=output, settings=_settings(tmp_path))
    assert calls == []
    assert output.read_text() == "preserve"


def test_resume_only_runs_not_run_keys_and_retains_parent(tmp_path, monkeypatch):
    import hashlib
    import json

    _fake_provider(monkeypatch, fail_at=2)
    parent = tmp_path / "parent.jsonl"
    first = chat_probe.run_probe(execute=True, max_calls=8, token_allowance=10000,
                                output=parent, settings=_settings(tmp_path))
    before = parent.read_bytes()
    calls = _fake_provider(monkeypatch)
    child = chat_probe.run_probe(execute=True, max_calls=8, token_allowance=10000,
                                output=None, settings=_settings(tmp_path), resume_from=parent)
    assert len(child) == 6
    assert len([c for c in calls if "request" in c]) == 6
    excluded = {r["case_id"] for r in first if r["status"] != "not_run"}
    assert not excluded.intersection({r["case_id"] for r in child})
    assert all(r["resume_parent_sha256"] == hashlib.sha256(before).hexdigest() for r in child)
    assert parent.read_bytes() == before
    assert json.loads(parent.read_text().splitlines()[1])["status"] == "failed"


def test_resume_rejects_changed_policy_before_any_provider_call(tmp_path, monkeypatch):
    import json

    import pytest

    _fake_provider(monkeypatch)
    parent = tmp_path / "parent.jsonl"
    rows = chat_probe.run_probe(execute=True, max_calls=1, token_allowance=10000,
                               output=None, settings=_settings(tmp_path))
    rows[0]["source_hashes"]["policy.py"] = "changed"
    parent.write_text("".join(json.dumps(r)+"\n" for r in rows))
    calls = _fake_provider(monkeypatch)
    with pytest.raises(ValueError, match="source differs"):
        chat_probe.run_probe(execute=True, max_calls=8, token_allowance=10000,
                             output=None, settings=_settings(tmp_path), resume_from=parent)
    assert calls == []
