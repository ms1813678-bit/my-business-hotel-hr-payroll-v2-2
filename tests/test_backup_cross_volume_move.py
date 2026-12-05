"""A move between two volumes: Windows refuses a directory-entry change across drives (WinError 17).

A hotel device can keep the archive or the temp directory on C: while the install lives on D:, so the restore
and its rollback both need a move that copies, verifies and then drops the source. Synthetic paths only.
"""
import errno


import pytest

from app.backup_workflow import _move_across_volumes


def _refuse_across_drives(monkeypatch, *, error):
    def replace(_source, _target):
        raise error
    monkeypatch.setattr('app.backup_workflow.os.replace', replace)


def test_a_directory_still_moves_when_rename_is_refused_across_drives(tmp_path, monkeypatch):
    source = tmp_path / 'photos.restore-new'
    (source / 'nested').mkdir(parents=True)
    (source / 'a.jpg').write_bytes(b'photo-a')
    (source / 'nested' / 'b.jpg').write_bytes(b'photo-b')
    target = tmp_path / 'employee_photos'
    # Windows reports the cross-drive refusal as winerror 17 with a separate errno.
    error = OSError(13, 'The system cannot move the file to a different disk drive.')
    error.winerror = 17
    _refuse_across_drives(monkeypatch, error=error)
    _move_across_volumes(source, target)
    assert (target / 'a.jpg').read_bytes() == b'photo-a'
    assert (target / 'nested' / 'b.jpg').read_bytes() == b'photo-b'
    assert not source.exists()


def test_a_file_still_moves_and_the_exdev_errno_is_the_same_case(tmp_path, monkeypatch):
    source = tmp_path / 'archive.zip.tmp'
    source.write_bytes(b'archive-bytes')
    target = tmp_path / 'archive.zip'
    _refuse_across_drives(monkeypatch, error=OSError(errno.EXDEV, 'Invalid cross-device link'))
    _move_across_volumes(source, target)
    assert target.read_bytes() == b'archive-bytes'
    assert not source.exists()


def test_another_os_error_is_still_raised_and_the_source_is_kept(tmp_path, monkeypatch):
    source = tmp_path / 'keep.tmp'
    source.write_bytes(b'keep')
    target = tmp_path / 'never.zip'
    _refuse_across_drives(monkeypatch, error=PermissionError(13, 'Access is denied'))
    with pytest.raises(PermissionError):
        _move_across_volumes(source, target)
    assert source.read_bytes() == b'keep'
    assert not target.exists()
