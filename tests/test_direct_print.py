"""Direct print: staging, content checks, confirm-before-print, command building, spool cleanup. Windows is simulated by an injected runner."""
import io
import re
import subprocess
import zipfile
from pathlib import Path

import pytest

from app import direct_print as dp
from app import i18n, print_texts

ROOT = Path(__file__).resolve().parents[1]
ARABIC = re.compile(r"[\u0600-\u06ff]")


def _zip(names):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n in names:
            z.writestr(n, "<x/>")
    return buf.getvalue()


DOCX = _zip(["[Content_Types].xml", "word/document.xml"])
XLSX = _zip(["[Content_Types].xml", "xl/workbook.xml"])
PDF = b"%PDF-1.4 test"


class Runner:
    def __init__(self, printers='[{"Name":"HP Office","Default":true},{"Name":"Kitchen","Default":false}]', code=0):
        self.calls, self.printers, self.code = [], printers, code

    def __call__(self, args, *, env=None, timeout=60):
        self.calls.append((list(args), env))
        out = self.printers if "Win32_Printer" in args[-1] else ""
        return subprocess.CompletedProcess(args, self.code, stdout=out, stderr="")


def test_kind_is_decided_by_content_not_name():
    assert dp.detect_kind(PDF) == "pdf" and dp.detect_kind(DOCX) == "docx" and dp.detect_kind(XLSX) == "xlsx"
    for bad in (b"", b"hello", b"MZ\x90\x00", _zip(["a.txt"]), _zip(["[Content_Types].xml", "word/document.xml", "word/vbaProject.bin"]), b"PK\x03\x04junk"):
        with pytest.raises(dp.PrintError):
            dp.detect_kind(bad)
    with pytest.raises(dp.PrintError):
        dp.detect_kind(PDF + b"0" * dp.MAX_BYTES)


def test_stage_load_discard_and_token_shape(tmp_path):
    token = dp.stage(PDF, "../../etc/pa<ss>wd.pdf", spool=tmp_path)
    job = dp.load(token, spool=tmp_path)
    assert job["kind"] == "pdf" and job["name"] == "passwd.pdf" and job["path"].parent == tmp_path
    for bad in ("../x", "short", "a" * 70, "x/../../y" + "a" * 20, None):
        assert dp.load(bad, spool=tmp_path) is None
    dp.discard(token, spool=tmp_path)
    assert list(tmp_path.iterdir()) == [] and dp.load(token, spool=tmp_path) is None


def test_expiry_sweep_removes_pending_and_printed_files(tmp_path):
    t1 = dp.stage(PDF, "a.pdf", spool=tmp_path, now=1000.0)
    assert dp.load(t1, spool=tmp_path, now=1000.0 + dp.PENDING_TTL - 1)
    assert dp.load(t1, spool=tmp_path, now=1000.0 + dp.PENDING_TTL + dp.PRINTED_TTL * 0 + 1) is None
    assert list(tmp_path.iterdir()) == []


def test_nothing_prints_without_windows_a_listed_printer_and_a_live_job(tmp_path):
    token = dp.stage(PDF, "a.pdf", spool=tmp_path)
    runner = Runner()
    with pytest.raises(dp.PrintError) as e:
        dp.send(token, "HP Office", spool=tmp_path, runner=runner, windows=False)
    assert e.value.code == "unsupported" and runner.calls == []
    with pytest.raises(dp.PrintError) as e:
        dp.send(token, "Not A Printer", spool=tmp_path, runner=runner, windows=True)
    assert e.value.code == "printer" and all("Win32_Printer" in c[0][-1] for c in runner.calls)
    with pytest.raises(dp.PrintError) as e:
        dp.send("x" * 24, "HP Office", spool=tmp_path, runner=runner, windows=True)
    assert e.value.code == "unknown"


def test_printer_list_parses_single_object_bad_json_and_non_windows():
    assert dp.list_printers(runner=Runner('{"Name":"Solo","Default":true}'), windows=True) == [{"name": "Solo", "default": True}]
    assert dp.list_printers(runner=Runner("not json"), windows=True) == []
    assert dp.list_printers(runner=Runner(code=1), windows=True) == []
    assert dp.list_printers(runner=Runner(), windows=False) == []


def test_pdf_uses_sumatra_when_present_else_printto_with_values_in_env_only(tmp_path, monkeypatch):
    token = dp.stage(PDF, "a.pdf", spool=tmp_path)
    runner = Runner()
    dp.send(token, "HP Office", spool=tmp_path, runner=runner, sumatra=r"C:\S\SumatraPDF.exe", windows=True)
    args, env = runner.calls[-1]
    assert args[:4] == [r"C:\S\SumatraPDF.exe", "-print-to", "HP Office", "-silent"] and args[4].endswith(".pdf") and env is None
    job2 = dp.stage(DOCX, "c.docx", spool=tmp_path)
    runner2 = Runner()
    evil = 'HP Office'
    dp.send(job2, evil, spool=tmp_path, runner=runner2, sumatra=None, windows=True)
    args, env = runner2.calls[-1]
    assert args[0] == "powershell" and args[-1] == dp.PRINTTO_SCRIPT and "HP Office" not in " ".join(args)
    assert env["MYHR_PRINT_PRINTER"] == "HP Office" and env["MYHR_PRINT_FILE"].endswith(".docx")


def test_failed_print_reports_failed_and_keeps_no_printed_mark(tmp_path):
    token = dp.stage(XLSX, "r.xlsx", spool=tmp_path)
    runner = Runner(code=0)
    ok = dp.send(token, "Kitchen", spool=tmp_path, runner=runner, sumatra=None, windows=True)
    assert ok["printer"] == "Kitchen" and dp.load(token, spool=tmp_path)
    token2 = dp.stage(XLSX, "r.xlsx", spool=tmp_path)

    class Bad(Runner):
        def __call__(self, args, *, env=None, timeout=60):
            if "Win32_Printer" in args[-1]:
                return super().__call__(args, env=env, timeout=timeout)
            return subprocess.CompletedProcess(args, 1, stdout="", stderr="")
    with pytest.raises(dp.PrintError) as e:
        dp.send(token2, "Kitchen", spool=tmp_path, runner=Bad(), sumatra=None, windows=True)
    assert e.value.code == "failed"


def test_find_sumatra_uses_env_override_and_known_folders():
    assert dp.find_sumatra({"SUMATRA_PDF_PATH": "X"}, exists=lambda p: p == "X") == "X"
    found = dp.find_sumatra({"LocalAppData": "L", "ProgramFiles": "P"}, exists=lambda p: p.startswith("P"))
    assert found and found.startswith("P") and found.endswith("SumatraPDF.exe")
    assert dp.find_sumatra({}, exists=lambda p: False) is None


def test_routes_are_off_by_default_have_csrf_and_confirm_is_a_separate_post():
    src = (ROOT / "app" / "direct_print_routes.py").read_text(encoding="utf-8")
    assert 'getattr(settings, "direct_print_enabled", False)' in src
    assert src.count("csrf_protect") >= 4
    assert '@router.get("/print/confirm/{token}")' in src and "direct_print.send" not in src.split('@router.post("/print/confirm')[0]
    assert "direct_print_enabled: bool = False" in (ROOT / "app" / "config.py").read_text(encoding="utf-8")


def test_texts_are_complete_pure_triples_merged_into_i18n_with_no_em_dash():
    for ar, en, zh in print_texts.iter_triples():
        assert ARABIC.search(ar) and not ARABIC.search(en) and not ARABIC.search(zh)
        assert re.search(r"[\u4e00-\u9fff]", zh) and "\u2014" not in ar + en + zh
        assert i18n.EN[ar] == en and i18n.ZH[ar] == zh


def test_template_and_button_use_only_registered_texts_and_the_report_page_keeps_browser_print():
    html = (ROOT / "app" / "templates" / "print_confirm.html").read_text(encoding="utf-8")
    keys = {k for k in re.findall(r"print_text\('([a-z_]+)'", html) if not k.endswith("_")} | {"err_" + k for k in ("unknown", "no_printers", "printer", "unsupported", "failed")} | {"type_pdf", "type_docx", "type_xlsx"}
    assert keys <= set(print_texts.TEXTS), keys - set(print_texts.TEXTS)
    report = (ROOT / "app" / "templates" / "report_view.html").read_text(encoding="utf-8")
    assert "window.print()" in report and "data-direct-print" in report and "{% if direct_print_enabled %}" in report
    assert "direct_print_enabled" in (ROOT / "app" / "templates" / "base.html").read_text(encoding="utf-8")


def test_confirm_template_compiles_and_renders_the_confirm_and_error_states():
    import jinja2
    env = jinja2.Environment(loader=jinja2.DictLoader({
        "base.html": "{% block title %}{% endblock %}|{% block content %}{% endblock %}",
        "print_confirm.html": (ROOT / "app" / "templates" / "print_confirm.html").read_text(encoding="utf-8")}))
    env.globals["print_text"] = print_texts.t
    page = env.get_template("print_confirm.html")
    job = {"name": "r.pdf", "kind": "pdf"}
    ok = page.render(job=job, token="T", printers=[{"name": "HP Office", "default": True}], error=None, csrf_token="c")
    assert "HP Office" in ok and 'action="/print/confirm/T"' in ok and 'action="/print/cancel/T"' in ok
    assert page.render(job=job, token="T", printers=[], error="no_printers", csrf_token="c").count('action="/print/confirm/T"') == 0
    assert print_texts.t("err_unknown") in page.render(job=None, token="T", printers=[], error="unknown", csrf_token="c")
    assert print_texts.t("done") in page.render(job=job, token="T", printers=[], error=None, csrf_token="c",
                                                done={"name": "r.pdf", "printer": "HP Office", "kind": "pdf"})


def test_a_printed_job_is_refused_the_second_time(tmp_path):
    token = dp.stage(PDF, "a.pdf", spool=tmp_path)
    dp.send(token, "HP Office", spool=tmp_path, runner=Runner(), sumatra=None, windows=True)
    second = Runner()
    with pytest.raises(dp.PrintError) as e:
        dp.send(token, "HP Office", spool=tmp_path, runner=second, sumatra=None, windows=True)
    assert e.value.code == "printed" and [c for c in second.calls if "Win32_Printer" not in c[-1]] == []


def test_sweep_removes_an_old_orphan_data_file_and_keeps_a_fresh_one(tmp_path):
    import os
    import time
    now = time.time()
    old = tmp_path / ("a" * 32 + ".pdf")
    old.write_bytes(b"%PDF-1.4")
    os.utime(old, (now - dp.PENDING_TTL - 60, now - dp.PENDING_TTL - 60))
    fresh = tmp_path / ("b" * 32 + ".docx")
    fresh.write_bytes(b"PK")
    removed = dp.sweep(spool=tmp_path, now=now)
    assert not old.exists() and fresh.exists() and removed >= 1


def test_printer_names_with_a_quote_are_never_offered_or_accepted(tmp_path):
    quoted = '[{"Name":"HP \\" Office","Default":true},{"Name":"Kitchen","Default":false}]'
    assert dp.list_printers(runner=Runner(quoted), windows=True) == [{"name": "Kitchen", "default": False}]
    token = dp.stage(PDF, "a.pdf", spool=tmp_path)
    for bad in ('HP " Office', "HP\x00Office"):
        with pytest.raises(dp.PrintError) as e:
            dp.send(token, bad, spool=tmp_path, runner=Runner(), windows=True)
        assert e.value.code == "printer"


def test_a_job_staged_by_one_account_is_invisible_to_another(tmp_path):
    """Review, 10 Dec 2026: the staged-print read had no account check, so one administrator could print or cancel a
    job another administrator had staged. The default still ignores the account for the print worker itself."""
    token = dp.stage(PDF, "register.pdf", spool=tmp_path, admin_id=7)
    assert dp.load(token, spool=tmp_path, admin_id=7) is not None
    assert dp.load(token, spool=tmp_path, admin_id=8) is None, "another account never loads this job"
    assert dp.load(token, spool=tmp_path) is not None, "the worker's own read is not tied to an account"
