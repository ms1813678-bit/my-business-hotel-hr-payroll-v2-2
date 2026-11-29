"""Fail a test that reads a non-ASCII file as text without an explicit encoding.

On Windows the default text encoding is the locale code page (cp1252), so a bare
read_text()/open() of an Arabic or Chinese source file raises UnicodeDecodeError
there and passes on Linux. The guard turns that into a failure on every platform.
Only calls made directly from files under tests/ are checked; pure-ASCII files are fine.
"""
import builtins
import io
import os
import pathlib
import sys

_TESTS = os.path.dirname(os.path.abspath(__file__)) + os.sep
_installed = False


def _check(file, caller_file):
    if not caller_file.startswith(_TESTS):
        return
    try:
        path = os.fspath(file)
        if isinstance(path, bytes):
            return
        with builtins.open(path, 'rb') as handle:
            data = handle.read()
    except (OSError, TypeError, ValueError):
        return
    if any(b > 127 for b in data):
        raise AssertionError(f'{path} contains non-ASCII bytes: read it with encoding="utf-8" '
                             f'(the Windows default code page cannot decode it)')


def _reads(mode):
    """True when the mode reads existing content ('r' and 'r+'); w, a and x do not."""
    return 'b' not in mode and 'r' in mode


def install():
    global _installed
    if _installed:
        return
    _installed = True
    real_open, real_read_text, real_path_open = builtins.open, pathlib.Path.read_text, pathlib.Path.open

    def guarded_open(file, mode='r', buffering=-1, encoding=None, *args, **kwargs):
        if encoding is None and _reads(mode) and not isinstance(file, int):
            _check(file, sys._getframe(1).f_code.co_filename)
        return real_open(file, mode, buffering, encoding, *args, **kwargs)

    def guarded_read_text(self, *args, **kwargs):
        encoding = args[0] if args else kwargs.get('encoding')
        if encoding is None:
            _check(self, sys._getframe(1).f_code.co_filename)
        return real_read_text(self, *args, **kwargs)

    def guarded_path_open(self, mode='r', *args, **kwargs):
        encoding = args[1] if len(args) > 1 else kwargs.get('encoding')
        if encoding is None and _reads(mode):
            _check(self, sys._getframe(1).f_code.co_filename)
        return real_path_open(self, mode, *args, **kwargs)

    builtins.open = guarded_open
    io.open = guarded_open
    pathlib.Path.read_text = guarded_read_text
    pathlib.Path.open = guarded_path_open
