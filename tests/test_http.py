import json

import httpx
import pytest

from puolueohjelmat import http

PDF = b"%PDF-1.4 fake"


@pytest.fixture
def fetcher(tmp_path, monkeypatch):
    monkeypatch.setattr(http, "DELAY_S", 0)
    calls = []

    def handler(request):
        calls.append(str(request.url))
        if request.url.path == "/doc.pdf":
            return httpx.Response(200, content=PDF, headers={"content-type": "application/pdf"})
        if request.url.path == "/page":
            return httpx.Response(200, content=b"<p>sivu</p>", headers={"content-type": "text/html"})
        if request.url.path == "/boom":
            raise httpx.ConnectError("refused", request=request)
        return httpx.Response(500)

    f = http.Fetcher(raw_dir=tmp_path / "raw")
    f._client = httpx.Client(transport=httpx.MockTransport(handler))
    f.calls = calls
    return f


def test_fetch_writes_body_and_sidecar_then_serves_cache(fetcher):
    r = fetcher.get("https://example.org/doc.pdf")
    assert r.ok and not r.cached and r.path.suffix == ".pdf"
    meta = json.loads((fetcher.raw_dir / f"{http.url_key(r.url)}.json").read_text(encoding="utf-8"))
    assert meta["status"] == 200 and meta["bytes"] == len(PDF) and meta["content_type"] == "application/pdf"
    again = fetcher.get("https://example.org/doc.pdf")
    assert again.cached and again.path == r.path and len(fetcher.calls) == 1


def test_html_body_gets_html_extension_and_decodes(fetcher):
    r = fetcher.get("https://example.org/page")
    assert r.path.suffix == ".html" and r.text() == "<p>sivu</p>"


def test_text_falls_back_to_cp1252(tmp_path):
    p = tmp_path / "b.html"
    p.write_bytes("päivä".encode("cp1252"))
    r = http.Response("u", "u", 200, "text/html", p, "t", True)
    assert r.text() == "päivä"


def test_text_without_body_names_the_url():
    r = http.Response("https://example.org/x", "u", 500, "", None, "t", True)
    with pytest.raises(ValueError, match="example.org/x"):
        r.text()


def test_http_error_and_transport_error_are_cached_as_failures(fetcher):
    r = fetcher.get("https://example.org/missing")
    assert r.status == 500 and not r.ok and r.path is None
    e = fetcher.get("https://example.org/boom")
    assert e.status == 0 and e.content_type == "error: ConnectError"
    assert fetcher.get("https://example.org/boom").cached  # a rebuild needs no network


def test_refresh_refetches(fetcher):
    fetcher.get("https://example.org/page")
    fetcher.refresh = True
    assert not fetcher.get("https://example.org/page").cached and len(fetcher.calls) == 2


def test_offline_miss_is_a_failed_response_and_not_cached(fetcher):
    fetcher.offline = True
    r = fetcher.get("https://example.org/page")
    assert not r.ok and r.status == 0 and "offline" in r.content_type and fetcher.calls == []
    assert not fetcher.raw_dir.exists() or not any(fetcher.raw_dir.iterdir())
    fetcher.offline = False
    assert fetcher.get("https://example.org/page").ok  # fetched on the next online run


def test_cached_sidecar_without_body_file(fetcher):
    r = fetcher.get("https://example.org/page")
    r.path.unlink()
    hit = fetcher.cached("https://example.org/page")
    assert hit.cached and hit.path is None and not hit.ok
