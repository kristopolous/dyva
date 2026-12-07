"""The `web` fetch's backend selection — pytest (`uv run pytest tests/test_web_fetch_method.py`).

Pins `_web_runner`: the default picks the best engine this machine has (a headless
browser), while method='curl' forces the raw-bytes curl path — the escape hatch for
pages that bot-block or JS-wall the browser. Pure given a monkeypatched probe; no
network, no subprocess.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dyva   # noqa: E402


def test_default_uses_the_probed_best_engine(monkeypatch):
    monkeypatch.setattr(dyva, "web_backend", lambda: ("lightpanda", "/opt/lightpanda"))
    name, path, runner = dyva._web_runner()
    assert name == "lightpanda"
    assert path == "/opt/lightpanda"
    assert runner is dyva._fetch_lightpanda


def test_default_chrome_engine_maps_to_chrome_runner(monkeypatch):
    monkeypatch.setattr(dyva, "web_backend", lambda: ("chrome", "/usr/bin/chromium"))
    name, _path, runner = dyva._web_runner()
    assert name == "chrome" and runner is dyva._fetch_chrome


def test_method_curl_forces_curl_over_the_browser(monkeypatch):
    # Even when a headless browser IS the best engine, method='curl' overrides it and
    # never consults web_backend — curl is the whole point when the browser got blocked.
    monkeypatch.setattr(dyva, "web_backend",
                        lambda: (_ for _ in ()).throw(AssertionError("must not probe")))
    monkeypatch.setattr(dyva.shutil, "which", lambda c: "/usr/bin/curl" if c == "curl" else None)
    name, path, runner = dyva._web_runner("curl")
    assert name == "curl"
    assert path == "/usr/bin/curl"
    assert runner is dyva._fetch_curl


def test_method_curl_is_case_and_space_insensitive(monkeypatch):
    monkeypatch.setattr(dyva.shutil, "which", lambda c: "/usr/bin/curl")
    for m in ("CURL", " curl ", "Curl"):
        assert dyva._web_runner(m)[0] == "curl", m


def test_unknown_method_falls_through_to_the_default(monkeypatch):
    # anything that isn't curl (None, "", "auto", "browser") = the default best-engine path
    monkeypatch.setattr(dyva, "web_backend", lambda: ("lightpanda", "/opt/lightpanda"))
    for m in (None, "", "auto", "browser", "lightpanda"):
        assert dyva._web_runner(m)[0] == "lightpanda", repr(m)


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-v"]))
