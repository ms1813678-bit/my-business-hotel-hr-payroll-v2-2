"""The report reads top-down: the summary strip, then the table at full width, then the comparison.

The narrow two-column split cut the table off at the fold, so the decision of 11 Dec 2026 puts the summary in one strip
across the page and lets the table take the full width. The comparison card is narrowed when the previous period has
no figures. This pins the order in the template itself, because a layout that is right in one screenshot is easy to
reorder in the next edit and nothing else would notice.
"""
import pathlib

TEMPLATE = pathlib.Path(__file__).resolve().parents[1] / 'app' / 'templates' / 'report_view.html'
CSS = pathlib.Path(__file__).resolve().parents[1] / 'app' / 'static' / 'app.css'


def test_the_summary_comes_before_the_table_and_the_comparison_after_it():
    source = TEMPLATE.read_text(encoding='utf-8')
    summary = source.index('report-summary-strip')
    table = source.index('report-table')
    comparison = source.index('report-comparison-card')
    assert summary < table < comparison, 'the report no longer reads summary, table, comparison'


def test_the_comparison_card_is_narrow_when_the_previous_period_is_empty():
    source = TEMPLATE.read_text(encoding='utf-8')
    assert 'report-comparison-card--empty' in source, 'the empty comparison card lost its narrow modifier'
    css = CSS.read_text(encoding='utf-8')
    assert '.report-comparison-card--empty' in css and '.report-comparison-card {' in css
    assert '.report-summary-strip .sum-strip { display: grid' in css, (
        'the summary strip is not a grid, so it will wrap unevenly again')
