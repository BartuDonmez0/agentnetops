"""Model cevabı ayrıştırma: şemaya sarılı cevap açılır, normal cevap değişmez."""

import json

from agentnetops.agents.loop import _parse_json


def test_schema_wrapped_answer_is_unwrapped():
    wrapped = {"type": "object", "required": ["root_causes", "evidence", "confidence"],
               "properties": {"root_causes": [{"fault_class": "interface_down", "device": "edge1"}],
                              "evidence": ["x"], "confidence": 0.8}}
    assert _parse_json("```json\n" + json.dumps(wrapped) + "\n```")["root_causes"][0]["device"] == "edge1"


def test_plain_answer_unchanged():
    plain = {"root_causes": [], "evidence": [], "confidence": 0.9, "properties": {"x": 1}}
    assert _parse_json(json.dumps(plain)) == plain


def test_runtime_rejects_well_formed_json_with_invalid_diagnosis_schema():
    from agentnetops.agents.loop import _validated_output

    assert _validated_output('diagnosis', '{"root_causes": "onaylandi"}') is None
    assert _validated_output('diagnosis', '{"root_causes": [], "evidence": [], "confidence": true}') is None
    assert _validated_output('diagnosis', '{"root_causes": [], "evidence": [], "confidence": NaN}') is None


def test_runtime_accepts_complete_valid_diagnosis_and_bounds_response_bytes():
    from agentnetops.agents.loop import _validated_output

    value = {'root_causes': [], 'evidence': ['kanıt'], 'confidence': 0.5}
    assert _validated_output('diagnosis', json.dumps(value, ensure_ascii=False)) == value
    value['evidence'] = ['ğ' * 40000]
    assert _validated_output('diagnosis', json.dumps(value, ensure_ascii=False)) is None


def test_runtime_rejects_deeply_nested_json_without_crashing():
    from agentnetops.agents.loop import _validated_output

    assert _validated_output('diagnosis', '{"root_causes":' + '[' * 1500 + '0' + ']' * 1500 + '}') is None


def test_runtime_rejects_invalid_unicode_without_crashing():
    from agentnetops.agents.loop import _validated_output

    assert _validated_output('diagnosis', '\ud800') is None
