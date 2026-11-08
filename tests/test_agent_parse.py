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
