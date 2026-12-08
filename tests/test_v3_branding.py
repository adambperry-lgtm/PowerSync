import pathlib
from fastapi.testclient import TestClient

from app.main import app


client = TestClient(app)


def test_version_endpoint_is_v3():
    resp = client.get("/api/version")
    assert resp.status_code == 200
    data = resp.json()
    assert data["version"].startswith("3.0.")
    assert data["changelog"][0]["version"].startswith("v3.0.")


def test_v3_static_brand_assets_exist():
    img_dir = pathlib.Path("app/static/img")
    for fname in [
        "logo.png",
        "favicon-16x16.png",
        "favicon-32x32.png",
        "apple-touch-icon.png",
        "icon-192.png",
        "icon-512.png",
    ]:
        assert (img_dir / fname).is_file(), f"Missing {fname}"
    assert pathlib.Path("app/static/manifest.webmanifest").is_file()


def test_index_html_v3_branding_and_palette():
    html = pathlib.Path("app/static/index.html").read_text(encoding="utf-8")
    assert "<title>PowerSync | AI Cycling Coach</title>" in html
    assert "PERSONALIZED AI CYCLING DS" in html
    assert "/static/img/logo.png" in html
    assert "/static/img/favicon-32x32.png" in html
    assert "/static/img/apple-touch-icon.png" in html
    assert "/static/manifest.webmanifest" in html
    assert 'id="btnThemeToggle"' not in html
    assert 'name="color-scheme" content="light"' in html
    assert "Data-driven training meets human passion" not in html
    assert '<span class="card-title">Daily Debrief and Outlook</span>' in html
    assert "#0052FF" not in html
    assert "#FF5E00" not in html

    js = pathlib.Path("app/static/js/app.js").read_text(encoding="utf-8")
    assert "function syncDailySectionOrder(" in js


def test_style_css_v3_palette_and_light_mode():
    css = pathlib.Path("app/static/css/style.css").read_text(encoding="utf-8")
    assert "--brand-navy: #0F172A;" in css
    assert "--brand-blue: #2563EB;" in css
    assert "--brand-cyan: #06B6D4;" in css
    assert "--brand-orange: #FF6B00;" in css
    assert 'color-scheme: light;' in css
    assert '[data-theme="dark"] {' not in css
    assert "#0052FF" not in css
    assert "#FF5E00" not in css
