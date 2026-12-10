"""The allowance refusal names a step the app has (Main, 10 Dec 2026).

It used to say "edit the carry first", and no screen edits carried_out_amount: it is computed from the month's net. The
refusal now says which of the two situations the month is in, and names the exit that exists - cancelling a draft later
run - or tells the truth when the figure is already committed.
"""
import pathlib
import re

SOURCE = pathlib.Path('app/payroll_allowances.py').read_text(encoding='utf-8')
TEMPLATE = pathlib.Path('app/templates/payroll_allowances.html').read_text(encoding='utf-8')


def test_the_refusal_has_a_branch_for_a_draft_later_month_and_one_for_a_committed_one():
    assert "'allowance_carry_draft'" in SOURCE
    assert "'allowance_carry_committed'" in SOURCE


def test_the_draft_branch_names_the_cancel_and_the_committed_branch_states_the_truth():
    draft = re.search(r"'allowance_carry_draft',\s*\n\s*'(.*?)'\s*\n?\s*% month_label", SOURCE, re.S).group(1)
    committed = re.search(r"'allowance_carry_committed',\s*\n\s*'(.*?)'\s*\n?\s*% month_label", SOURCE, re.S).group(1)
    assert 'الغِ مسير الشهر اللاحق' in draft          # the cancel that exists
    assert 'اعتمد الشهر زي ما هو' in committed        # no exit invented
    assert 'عدّل الترحيل أولاً' not in draft + committed


def test_the_page_can_print_both_situations():
    assert 'error == "allowance_carry_draft"' in TEMPLATE
    assert 'error == "allowance_carry_committed"' in TEMPLATE
