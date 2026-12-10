from app.i18n import translate_html


def test_arabic_is_default_and_document_direction_is_rtl():
    rendered = translate_html('<html lang="ar" dir="rtl"><body><h1>لوحة التحكم</h1></body></html>', "ar")
    assert '<html lang="ar" dir="rtl">' in rendered
    assert "لوحة التحكم" in rendered


def test_english_translation_sets_ltr_and_translates_static_content():
    rendered = translate_html(
        '<html lang="ar" dir="rtl"><body><h1>لوحة التحكم</h1><input placeholder="أدخل اسم المستخدم" value="اسم الموظف"></body></html>',
        "en",
    )
    assert '<html lang="en" dir="ltr">' in rendered
    assert "<h1>Dashboard</h1>" in rendered
    assert 'placeholder="Enter your username"' in rendered
    # Values and employee-entered content must not be translated.
    assert 'value="اسم الموظف"' in rendered


def test_simplified_chinese_translation_sets_ltr_and_zh_cn_locale():
    rendered = translate_html(
        '<html lang="ar" dir="rtl"><body><h1>لوحة التحكم</h1><p>الموظفون النشطون</p></body></html>',
        "zh",
    )
    assert '<html lang="zh-CN" dir="ltr">' in rendered
    assert "<h1>仪表盘</h1>" in rendered
    assert "<p>在职员工</p>" in rendered


def test_scripts_and_user_content_are_not_modified():
    source = (
        '<html lang="ar" dir="rtl"><body><script>const label = "لوحة التحكم";</script>'
        '<textarea>اسم الموظف</textarea><p>لوحة التحكم</p></body></html>'
    )
    rendered = translate_html(source, "en")
    assert 'const label = "لوحة التحكم";' in rendered
    assert "<textarea>اسم الموظف</textarea>" in rendered
    assert "<p>Dashboard</p>" in rendered


def test_base_layout_uses_no_remote_font_or_script_assets():
    from pathlib import Path

    base = Path("app/templates/base.html").read_text(encoding="utf-8")
    css = Path("app/static/app.css").read_text(encoding="utf-8")

    assert "fonts.googleapis.com" not in base
    assert "fonts.gstatic.com" not in base
    assert "https://" not in base
    assert "@import url(" not in css


def test_data_no_translate_preserves_user_content():
    """Stored/user text must render byte-identical even when it exactly
    matches a catalog string; interface labels around it still translate."""
    from app.i18n import translate_html

    html = (
        '<div class="ai-msg">'
        '<span class="ai-msg-role">المساعد</span>'
        '<span class="ai-msg-text" data-no-translate>كم عدد الموظفين النشطين؟</span>'
        '</div>'
    )
    en = translate_html(html, "en")
    assert "Assistant" in en  # interface label translated
    assert "كم عدد الموظفين النشطين؟" in en  # user content untouched
    assert "How many active employees" not in en
    # translation resumes after the opted-out element
    html2 = (
        '<span data-no-translate>كم عدد الموظفين النشطين؟</span>'
        '<span>المساعد</span>'
    )
    en2 = translate_html(html2, "en")
    assert "كم عدد الموظفين النشطين؟" in en2 and "Assistant" in en2


def test_label_prefix_with_known_fallback_suffix_translates_fully():
    from app.i18n import translate_text
    assert translate_text("الدقائق المقترحة: غير محسوبة", "en") == "Suggested Minutes: Not Calculated"
    assert translate_text("الدقائق المقترحة: 320", "en") == "Suggested Minutes: 320"


def test_the_audit_sees_every_catalog_the_app_registers():
    """I18N-1 (9 Dec 2026): the audit imported only app.i18n, so the strings each feature module registers through
    app/threeway_plugins.py looked untranslated. The screen rendered English and Chinese the whole time; the tool was
    blind to its catalog. This pins the tool at zero missing, so the same false positive cannot come back silently."""
    import os
    import subprocess
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    # Bytes, decoded here as UTF-8, and an explicit environment: on the Windows runner the text-mode capture came
    # back as None, so the assertion raised TypeError instead of reporting what the audit printed (Main, 10 Dec 2026).
    # The child writes Arabic, so its own output must be UTF-8 there too rather than the console code page.
    env = dict(os.environ, PYTHONIOENCODING='utf-8', PYTHONUTF8='1')
    done = subprocess.run([sys.executable, str(root / 'scripts' / 'i18n_audit.py')],
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120, env=env)
    out = (done.stdout or b'').decode('utf-8', 'replace')
    err = (done.stderr or b'').decode('utf-8', 'replace')
    assert done.returncode == 0, err[-2000:]
    assert 'ARABIC SOURCE MISSING EN (0)' in out, out[:2000]
    assert 'ARABIC SOURCE MISSING ZH (0)' in out, out[:2000]
