"""Approval cannot be reused for changed proposals or observable configurations."""

import asyncio
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from agentnetops.agents.loop import Usage
from agentnetops.netops.approval import proposal_digest, snapshot_digest
from agentnetops.netops.changes import FrrChange, Proposal
from agentnetops.netops.runner import RunnerError
from agentnetops.netops.state import DeviceState, LinkState
from agentnetops.orchestrator import pipeline
from agentnetops.orchestrator.cli import DONE


def baseline():
    return {name: DeviceState(name, 'router ospf\n', {'eth1': LinkState('eth1', True, 1500)},
                             'ip protocol icmp counter packets 10 bytes 840 accept')
            for name in ['core1', 'core2']}


def test_state_digest_ignores_only_counter_values_and_dict_order():
    before = baseline()
    after = dict(reversed(list(deepcopy(before).items())))
    after['core2'].firewall = 'ip protocol icmp counter packets 11 bytes 924 accept'
    assert snapshot_digest(before) == snapshot_digest(after)
    after['core2'].firewall = 'ip protocol icmp counter packets 11 bytes 924 drop'
    assert snapshot_digest(before) != snapshot_digest(after)


@pytest.mark.parametrize('field', ['config', 'link', 'mtu', 'qdisc'])
def test_state_digest_detects_observable_configuration_drift(field):
    before, after = baseline(), baseline()
    state = after['core2']
    if field == 'config':
        state.running_config += 'network 10.0.0.0/8 area 0\n'
    elif field == 'link':
        state.links['eth1'].up = False
    elif field == 'mtu':
        state.links['eth1'].mtu = 1400
    else:
        state.links['eth1'].qdisc = 'netem loss 20%'
    assert snapshot_digest(before) != snapshot_digest(after)


@pytest.mark.parametrize('case', ['same', 'counter', 'proposal', 'state', 'metadata', 'capture_failure', 'missing'])
def test_preapply_guard_binds_original_validation_context(monkeypatch, tmp_path, case):
    original, changed = baseline(), baseline()
    if case in {'state', 'metadata'}:
        changed['core2'].running_config = 'router ospf\n passive-interface eth1\n'
    elif case == 'counter':
        changed['core1'].firewall = 'ip protocol icmp counter packets 99 bytes 9999 accept'
    captures = Mock(side_effect=[original, RunnerError('unreadable') if case == 'capture_failure' else changed])
    monkeypatch.setattr(pipeline.netstate, 'capture_all', captures)
    monkeypatch.setattr(pipeline.Intent, 'load', lambda path: NS(routers=['core1', 'core2']))
    monkeypatch.setattr(pipeline, 'DockerRunner', lambda **kwargs: object())
    monkeypatch.setattr(pipeline, 'collect_diagnosis_observations', lambda *args: [])
    monkeypatch.setattr(pipeline.policy, 'check', lambda *args: [])
    monkeypatch.setattr(pipeline.twin, 'validate', lambda *args: NS(
        ok=True, duration_s=0, note='', after=[], failures=lambda: []))
    save = Mock(return_value=Path('test-backup.json'))
    apply = Mock()
    monkeypatch.setattr(pipeline.netstate, 'save_snapshot', save)
    monkeypatch.setattr(pipeline.netstate, 'apply', apply)
    monkeypatch.setattr(pipeline, 'wait_stable_healthy', lambda *args: (True, []))
    proposal = Proposal('test')
    proposal.frr = [FrrChange(
        'core1', ('interface eth1', 'description test'))]
    original_digest = proposal_digest(proposal)

    async def agent(*args, **kwargs):
        return NS(output={'diagnosis': {'root_causes': [{'device': 'core1'}]},
                          'proposal': proposal.to_dict()}, usage=Usage())

    validate = pipeline._validate
    if case == 'missing':
        def without_binding(*args):
            ok, reasons, info = validate(*args)
            info.pop('state_sha256')
            return ok, reasons, info
        monkeypatch.setattr(pipeline, '_validate', without_binding)

    def approve(diagnosis, current_proposal, validation):
        assert validation['proposal_sha256'] == original_digest
        if case == 'proposal':
            current_proposal.summary = 'changed after validation'
        if case == 'metadata':
            validation['state_sha256'] = snapshot_digest(changed)
        return True

    settings = NS(intent_file=tmp_path / 'intent.yaml', lab_name='test', state_dir=tmp_path,
                  max_fix_attempts=1, topology_file=tmp_path / 'topology.yml', rollback_timeout_s=1)
    out = asyncio.run(pipeline.handle({}, settings, approve, architecture='single', ev=Mock(), agent_runner=agent))
    if case in {'same', 'counter'}:
        assert out.status == 'applied'
        assert save.call_args.args[0] == {'core1': changed['core1']}
        apply.assert_called_once()
        assert captures.call_count == 2
    else:
        assert out.status == 'approval_context_changed'
        assert out.attempts[-1]['approval_guard']
        save.assert_not_called()
        apply.assert_not_called()
    assert DONE['approval_context_changed'] == 'basarisiz'
