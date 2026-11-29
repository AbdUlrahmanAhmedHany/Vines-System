import json
import struct


def png_size(data: bytes):
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    return struct.unpack(">II", data[16:24])


def test_manifest_is_valid_and_served_from_the_root(client):
    response = client.get("/manifest.webmanifest")
    assert response.status_code == 200
    assert response.mimetype == "application/manifest+json"
    assert response.headers["Cache-Control"] == "no-cache"
    manifest = json.loads(response.data)
    assert manifest["name"] and manifest["short_name"] == "Vines"
    assert manifest["start_url"] == "/" and manifest["scope"] == "/"
    assert manifest["display"] == "standalone"
    assert manifest["theme_color"] and manifest["background_color"]
    sizes = {(i["sizes"], i["purpose"]) for i in manifest["icons"]}
    assert ("192x192", "any") in sizes and ("512x512", "any") in sizes and ("512x512", "maskable") in sizes


def test_every_manifest_icon_exists_with_its_declared_size(client):
    for icon in json.loads(client.get("/manifest.webmanifest").data)["icons"]:
        response = client.get(icon["src"])
        assert response.status_code == 200 and response.mimetype == "image/png", icon
        width, height = (int(n) for n in icon["sizes"].split("x"))
        assert png_size(response.data) == (width, height), icon


def test_page_links_the_manifest_and_icons(client):
    html = client.get("/").get_data(as_text=True)
    assert 'rel="manifest" href="/manifest.webmanifest"' in html
    assert 'rel="apple-touch-icon"' in html and "apple-mobile-web-app-capable" in html
    assert 'id="installBtn"' in html
    for path in ("/static/icons/apple-touch-icon.png", "/static/icons/favicon-32.png"):
        assert client.get(path).status_code == 200


def test_service_worker_is_served_from_the_root_with_site_wide_scope(client):
    response = client.get("/sw.js")
    assert response.status_code == 200
    assert response.mimetype == "text/javascript"
    assert response.headers["Service-Worker-Allowed"] == "/"
    assert response.headers["Cache-Control"] == "no-cache"


def test_service_worker_never_touches_data_or_other_sites():
    from pathlib import Path

    source = (Path(__file__).resolve().parents[2] / "app/static/sw.js").read_text()
    assert 'startsWith("/api/")' in source  # API answers are not intercepted or stored
    assert "self.location.origin" in source  # Supabase and other origins are not intercepted
    assert 'request.method !== "GET"' in source  # writes always go straight to the network


def test_offline_page_is_available_and_needs_no_inline_script_or_style(client):
    response = client.get("/static/offline.html")
    html = response.get_data(as_text=True)
    assert response.status_code == 200 and "offline" in html.lower()
    assert "<script" not in html and "<style" not in html  # the site's security policy forbids both inline
