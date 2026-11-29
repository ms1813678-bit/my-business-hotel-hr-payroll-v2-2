"""validate_backup_root: the real require_external=True branch, and no folder is created for a refused path."""
import os
from pathlib import Path

import pytest

from app import backup_workflow as bw


def test_relative_path_refused_and_nothing_created(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ValueError, match="absolute"):
        bw.validate_backup_root("relative/backups", require_external=True)
    assert not (tmp_path / "relative").exists()


@pytest.mark.skipif(os.name == "nt", reason="same-device rule is the POSIX branch")
def test_same_device_refused_and_nothing_created(monkeypatch):
    target = Path(bw.PROJECT_ROOT) / "var" / "refused_backup_root" / "nested"
    assert not target.parent.exists()
    with pytest.raises(ValueError, match="separate mounted drive"):
        bw.validate_backup_root(str(target), require_external=True)
    assert not target.parent.exists()
    assert not target.exists()


@pytest.mark.skipif(os.name == "nt", reason="same-device rule is the POSIX branch")
def test_other_device_is_accepted_and_created(tmp_path, monkeypatch):
    real_stat = os.stat
    app_dev = real_stat(bw.PROJECT_ROOT).st_dev

    class FakeStat:
        def __init__(self, st):
            self.st_dev = app_dev + 1

    def fake_stat(path, *args, **kwargs):
        st = real_stat(path, *args, **kwargs)
        if Path(path) == Path(bw.PROJECT_ROOT):
            return st
        return FakeStat(st)

    real_os = bw.os

    class _FakeStatOs:
        stat = staticmethod(fake_stat)

        def __getattr__(self, item):
            return getattr(real_os, item)

    monkeypatch.setattr(bw, "os", _FakeStatOs())
    target = tmp_path / "ext" / "backups"
    result = bw.validate_backup_root(str(target), require_external=True)
    assert result.is_dir()


def _fake_windows(monkeypatch, drives):
    real_os = bw.os

    class _FakeNtOs:
        name = "nt"

        def __getattr__(self, item):
            return getattr(real_os, item)

    monkeypatch.setattr(bw, "os", _FakeNtOs())
    monkeypatch.setenv("SystemRoot", "C:\\Windows")
    monkeypatch.setattr(bw, "_drive_of", lambda p: drives.get(str(p), "e:"))


def test_windows_system_or_app_drive_refused_before_creating(tmp_path, monkeypatch):
    target = tmp_path / "on_c" / "backups"
    drives = {str(target): "c:", str(bw.PROJECT_ROOT): "d:", "C:\\Windows": "c:"}
    _fake_windows(monkeypatch, drives)
    with pytest.raises(ValueError, match="different from both"):
        bw.validate_backup_root(str(target), require_external=True)
    assert not target.parent.exists()
    drives[str(target)] = "d:"
    with pytest.raises(ValueError, match="different from both"):
        bw.validate_backup_root(str(target), require_external=True)
    assert not target.parent.exists()


def test_windows_other_drive_accepted(tmp_path, monkeypatch):
    target = tmp_path / "usb" / "backups"
    drives = {str(target): "e:", str(bw.PROJECT_ROOT): "d:", "C:\\Windows": "c:"}
    _fake_windows(monkeypatch, drives)
    assert bw.validate_backup_root(str(target), require_external=True).is_dir()
