import io
import sys

import pytest


def test_bare_read_of_non_ascii_file_fails(tmp_path):
    f = tmp_path / 'ar.txt'
    f.write_bytes('مرحبا'.encode('utf-8'))
    with pytest.raises(AssertionError, match='non-ASCII'):
        f.read_text()
    with pytest.raises(AssertionError, match='non-ASCII'):
        open(f)
    with pytest.raises(AssertionError, match='non-ASCII'):
        with f.open():
            pass
    assert f.read_text(encoding='utf-8') == 'مرحبا'
    assert open(f, 'rb').read()
    with open(f, encoding='utf-8') as handle:
        assert handle.read() == 'مرحبا'


def test_ascii_files_and_missing_files_are_not_blocked(tmp_path):
    f = tmp_path / 'a.txt'
    f.write_text('plain', encoding='ascii')
    assert f.read_text() == 'plain'
    with pytest.raises(FileNotFoundError):
        (tmp_path / 'none.txt').read_text()


def _arabic(tmp_path):
    f = tmp_path / 'ar.txt'
    f.write_bytes('مرحبا'.encode('utf-8'))
    return f


def test_write_modes_on_non_ascii_file_are_not_blocked(tmp_path):
    f = _arabic(tmp_path)
    with open(f, 'a', encoding=None) as handle:
        handle.write('x')
    with f.open('w') as handle:
        handle.write('y')
    new = tmp_path / 'new.txt'
    with open(new, 'x') as handle:
        handle.write('z')
    f.write_bytes('مرحبا'.encode('utf-8'))


def test_read_plus_mode_is_blocked(tmp_path):
    f = _arabic(tmp_path)
    with pytest.raises(AssertionError, match='non-ASCII'):
        open(f, 'r+')
    with pytest.raises(AssertionError, match='non-ASCII'):
        f.open('r+')


def test_io_open_is_blocked(tmp_path):
    f = _arabic(tmp_path)
    with pytest.raises(AssertionError, match='non-ASCII'):
        io.open(f)
    with io.open(f, encoding='utf-8') as handle:
        assert handle.read() == 'مرحبا'


def test_read_text_forwards_positional_and_keyword_arguments(tmp_path):
    f = _arabic(tmp_path)
    assert f.read_text('utf-8') == 'مرحبا'
    assert f.read_text(encoding='utf-8', errors='strict') == 'مرحبا'
    if sys.version_info >= (3, 13):
        assert f.read_text(encoding='utf-8', newline='') == 'مرحبا'
    with pytest.raises(AssertionError, match='non-ASCII'):
        f.read_text(errors='strict')
    with f.open('r', -1, 'utf-8') as handle:
        assert handle.read() == 'مرحبا'
