"""`Hide dyva` must see the REAL client, not the reverse proxy — pytest.

dyva runs behind a reverse proxy (9ol.es/:11434 -> localhost), so the raw TCP peer
(`request.remote`) is the proxy's own 127.0.0.1 for EVERY request. The rest of the code already
reads the real client from `X-Forwarded-For or request.remote` (e.g. the rate-limit peer); the
hide middleware did not, so its localhost bypass matched every proxied request and the feature was
a silent no-op in production. These pin the client-IP resolution and the 404 decision.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dyva   # noqa: E402

MOZ = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"
CURL = "curl/8.5.0"


def test_real_client_ip_prefers_first_forwarded_hop():
    # "client, proxy1, proxy2" -> the original client is the leftmost entry.
    assert dyva._real_client_ip("127.0.0.1", "203.0.113.5") == "203.0.113.5"
    assert dyva._real_client_ip("127.0.0.1", "203.0.113.5, 10.0.0.1") == "203.0.113.5"
    assert dyva._real_client_ip("127.0.0.1", "  203.0.113.5 , 10.0.0.1 ") == "203.0.113.5"


def test_real_client_ip_falls_back_to_peer():
    assert dyva._real_client_ip("198.51.100.2", None) == "198.51.100.2"
    assert dyva._real_client_ip("198.51.100.2", "") == "198.51.100.2"
    assert dyva._real_client_ip("198.51.100.2", "   ") == "198.51.100.2"


def test_off_never_blocks():
    assert dyva._hide_dyva_404(False, "127.0.0.1", "203.0.113.5", CURL, "/") is False


def test_proxied_curl_is_blocked():
    # THE REGRESSION: proxy makes request.remote=127.0.0.1, but the forwarded client is remote and
    # non-browser -> must 404. The old code read only request.remote and let this straight through.
    assert dyva._hide_dyva_404(True, "127.0.0.1", "203.0.113.5", CURL, "/") is True


def test_proxied_browser_passes():
    assert dyva._hide_dyva_404(True, "127.0.0.1", "203.0.113.5", MOZ, "/") is False


def test_empty_ua_proxied_is_blocked():
    assert dyva._hide_dyva_404(True, "127.0.0.1", "203.0.113.5", "", "/") is True
    assert dyva._hide_dyva_404(True, "127.0.0.1", "203.0.113.5", None, "/") is True


def test_direct_localhost_always_passes():
    # A genuinely local client (no proxy hop) keeps the bypass even without a browser UA.
    assert dyva._hide_dyva_404(True, "127.0.0.1", None, CURL, "/") is False
    assert dyva._hide_dyva_404(True, "::1", None, CURL, "/") is False


def test_forwarded_localhost_passes():
    # Proxy on the same box forwarding a localhost client.
    assert dyva._hide_dyva_404(True, "127.0.0.1", "127.0.0.1", CURL, "/") is False


def test_api_paths_always_reachable_to_non_browsers():
    # /v1 and /api stay open to curl/SDK clients even when hiding the UI.
    for p in ("/v1/chat/completions", "/v1", "/api/tags", "/api", "/api/chat"):
        assert dyva._hide_dyva_404(True, "127.0.0.1", "203.0.113.5", CURL, p) is False, p


def test_non_api_page_for_proxied_curl_is_blocked():
    for p in ("/", "/dashboard-models", "/stats"):
        assert dyva._hide_dyva_404(True, "127.0.0.1", "203.0.113.5", CURL, p) is True, p


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-v"]))
