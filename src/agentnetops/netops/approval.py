"""Bind approval to a proposal and the observable configuration used by its twin.

This detects drift; it is not an atomic network transaction or an authorization token.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict

from .changes import Proposal
from .state import DeviceState


def _digest(value: object) -> str:
    raw = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()


def proposal_digest(proposal: Proposal) -> str:
    return _digest(proposal.to_dict())


def snapshot_digest(states: dict[str, DeviceState]) -> str:
    normalized = {}
    for name, state in states.items():
        record = asdict(state)
        # nft counters change with ordinary traffic; preserve rule order and semantics.
        record['firewall'] = re.sub(r'\bcounter packets \d+ bytes \d+\b', 'counter', state.firewall)
        normalized[name] = record
    return _digest(normalized)
