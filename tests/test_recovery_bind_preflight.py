from pathlib import Path

import pytest
import yaml

from agentnetops.experiments.recovery import RuntimeInputsMissing, _verify_bind_sources


def topology(tmp_path, bindings):
    path = tmp_path / 'topology.clab.yml'
    path.write_text(yaml.safe_dump({'topology': {'nodes': {'r1': {'binds': bindings}}}}))
    return path


def test_preflight_accepts_existing_relative_and_absolute_inputs_without_reading_contents(tmp_path, monkeypatch):
    source = tmp_path / 'runtime.conf'
    source.write_text('do not read contents')
    path = topology(tmp_path, ['runtime.conf:/etc/config:ro', f'{source}:/etc/other:ro'])
    original = Path.read_text

    def read_only_topology(self, *args, **kwargs):
        assert self == path, 'credential/config content must not be inspected'
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Path, 'read_text', read_only_topology)
    _verify_bind_sources(path)


def test_preflight_missing_inputs_reports_count_without_sensitive_paths(tmp_path):
    path = topology(tmp_path, ['private-secret.key:/etc/key:ro'])
    with pytest.raises(RuntimeInputsMissing) as exc:
        _verify_bind_sources(path)
    assert '1 bind' in str(exc.value)
    assert 'AGENTNETOPS_LAB_DIR' in str(exc.value)
    assert 'private-secret' not in str(exc.value)


def test_preflight_rejects_dangling_link(tmp_path):
    (tmp_path / 'generated').symlink_to(tmp_path / 'absent')
    with pytest.raises(RuntimeInputsMissing):
        _verify_bind_sources(topology(tmp_path, ['generated:/etc/config']))
