"""Every pinned runtime input must trigger both isolated qualification jobs."""
import fnmatch
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NAMES = ('windows-integrated-candidate.yml', 'windows-integrated-candidate-ifeo-off.yml')


def workflow_relative_path(path, root):
    return path.relative_to(root).as_posix()


def paths(name):
    """The inputs the workflow's own comment names, since it no longer carries a push filter."""
    text = (ROOT / '.github/workflows' / name).read_text()
    line = next(line for line in text.splitlines() if line.startswith('# Inputs it pins:'))
    return [item.strip() for item in line.split(':', 1)[1].split(',') if item.strip()]


def test_both_workflows_are_manual_only_and_name_the_inputs_they_pin():
    inputs = {'app/__init__.py'}
    for manifest in ('SOURCE-SHA256.json', 'PRODUCT-SHA256.json'):
        p = ROOT / 'verification/windows_integrated_candidate' / manifest
        inputs.update(json.loads(p.read_text()))
        inputs.add(workflow_relative_path(p, ROOT))
    for name in NAMES:
        text = (ROOT / '.github/workflows' / name).read_text()
        # Manual only: always red on a harness that covers nothing in the product teaches the team to read past red
        # (16 Dec 2026). The pinned inputs are still named, as the list to check when someone runs it by hand.
        assert 'workflow_dispatch:' in text
        assert 'push:' not in text and 'branches: [ui-overhaul]' not in text
        assert 'DLL_INIT_FAILED' in text and 'Manual only' in text
        named = paths(name)
        for source in inputs:
            assert source in named or any(
                source.startswith(pattern.rstrip('*')) for pattern in named), (name, source)
        assert 'timeout-minutes: 15' in text
        assert 'permissions:\n  contents: read' in text


def test_workflow_manifest_paths_use_posix_separators_on_every_host():
    from pathlib import PureWindowsPath
    path=PureWindowsPath('verification/windows_integrated_candidate/SOURCE-SHA256.json')
    root=PureWindowsPath('C:/repo')
    normalized=workflow_relative_path(root/path,root)
    assert normalized=='verification/windows_integrated_candidate/SOURCE-SHA256.json'
    assert any(fnmatch.fnmatchcase(normalized,p) for p in paths(NAMES[0]))
    assert not any(fnmatch.fnmatchcase(str(path),p) for p in paths(NAMES[0]))
