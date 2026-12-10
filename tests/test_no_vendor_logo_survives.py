"""The vendor logo is off the product, not only off the three templates.

Main, 10 Dec 2026: the sidebar, the footer and the app icon were changed, but the Windows installer still pointed the
Start menu at the vendor icon, so the logo would have stayed on the hotel's laptop and the branding test would not have
seen it: that test reads three templates and never the installer. This reads every template, the installer and the
Windows setup script, and it refuses a vendor asset left in the folder the installer copies.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_no_page_installer_or_setup_script_names_the_vendor_logo():
    files = sorted((ROOT / "app" / "templates").glob("*.html"))
    files += sorted((ROOT / "installer").glob("*.iss"))
    files += [ROOT / "scripts" / "windows" / "setup.ps1"]
    # The stylesheet ships with the installer too, and a comment in it still carried the vendor name after the pages
    # were cleaned (Main, 10 Dec 2026): a sweep that reads only templates misses a shipped file.
    files += sorted((ROOT / "app" / "static").glob("*.css"))
    assert len(files) > 5, "the sweep found fewer files than the product has surfaces"
    offenders = [str(f.relative_to(ROOT)) for f in files if "hony" in f.read_text(encoding="utf-8").lower()]
    assert offenders == []


def test_the_start_menu_icon_is_the_hotel_logo():
    iss = (ROOT / "installer" / "MYBusinessHotelHR.iss").read_text(encoding="utf-8")
    assert iss.count(r'IconFilename: "{app}\app\static\hotel.ico"') == 2


def test_no_vendor_logo_asset_is_distributed():
    """`app/**` is what the installer copies, so a vendor asset left there ships to the hotel's laptop."""
    static = ROOT / "app" / "static"
    assert sorted(p.name for p in static.glob("*") if "hony" in p.name.lower()) == []
    assert (static / "hotel.ico").is_file()
