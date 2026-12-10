"""Local presentation-only invariants for the owner's selected theme and logos."""
from pathlib import Path
import hashlib
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / 'app/static'


def test_the_removed_vendor_logo_is_not_drawn_on_any_page():
    """A delegated decision of 10 Dec 2026: the HOnY logo leaves the sidebar, the footer and the app icon, and the hotel
    logo takes its place. The asset files stay on disk; no template may point at them."""
    for name in ('base.html', 'login.html', 'recover.html'):
        text = (ROOT / 'app/templates' / name).read_text(encoding="utf-8")
        assert 'hony' not in text.lower(), name


def test_shared_brand_surfaces_use_the_hotel_logo():
    base = (ROOT / 'app/templates/base.html').read_text(encoding="utf-8")
    login = (ROOT / 'app/templates/login.html').read_text(encoding="utf-8")
    # Sidebar badge, footer credit and app icon are the hotel's own logo.
    assert base.count('src="/static/logo-badge.png"') == 2   # sidebar brand row and footer credit
    assert '/static/hotel.ico' in base and '/static/hotel.ico' in login
    assert 'src="/static/logo.png"' in login
    assert 'alt="M.Y. BUSINESS HOTEL"' in base


def test_decorations_are_not_inputs_or_print_content():
    css = (STATIC / 'app.css').read_text(encoding="utf-8")
    assert 'pointer-events: none' in css
    assert '.theme-corners, .theme-lotus { display: none !important; }' in css
    for file in ['base.html', 'login.html']:
        text = (ROOT / 'app/templates' / file).read_text(encoding="utf-8")
        assert text.count('class="theme-corners" aria-hidden="true"') == 1
    assert 'theme-lotus' not in (ROOT / 'app/templates/base.html').read_text(encoding="utf-8")


def test_approved_hotel_print_asset_is_original():
    assert hashlib.sha256((STATIC / 'hotel-logo-print-approved.png').read_bytes()).hexdigest() == '29f48c7b17551b330e9722d3465abc1b964ea0872bb5ac5a5007cf23a4f0e3a8'


def test_desktop_icon_is_the_hotel_logo_multiresolution_ico():
    import struct
    data = (STATIC / 'hotel.ico').read_bytes()
    reserved, kind, count = struct.unpack('<HHH', data[:6])
    assert reserved == 0 and kind == 1 and count == 7
    assert all((STATIC / p).exists() for p in ['theme/corner.svg', 'theme/lotus.svg'])
