"""FOFA moved results off the server-rendered /result page into a client-side
Nuxt SPA that fetches them from api.fofa.info — so the old HTML scrape of
`data-clipboard-text` spans returns an empty shell (verified: a Dec-26 page had
10 result spans; Dec-28+ pages are a uniform ~51.6 KB shell with zero). These
pin the replacement: `_fetch_web` now calls the JSON search API with the browser's
own credentials and parses `data.assets[]`.
(`uv run pytest graflex/tests/test_fofa_json_fetch.py -q`)

Auth model (confirmed live against the real endpoint): the request is
authenticated by the `authorization` JWT header + the session cookie; the `sign`
param is NOT validated server-side (swapping its characters still returns data),
so we send a placeholder. Error codes observed live: code 0 = ok,
code -23 "Token invalid" = dead creds, code 45012 = frequency throttle.

Faked HTTP layer — no network. `requests.get` is monkeypatched, matching
test_fofa_timeout.py so both pin the same function.
"""
import json
import os
import shutil
import sys

import pytest
import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
import graflex  # noqa: E402


class _Resp:
    def __init__(self, status, payload, text=None):
        self.status_code = status
        self._payload = payload
        # In the real client resp.text IS the JSON body — _fetch_web writes it to the
        # cache file and _parse_fofa_json re-reads that file, so text must serialize it.
        if text is not None:
            self.text = text
        elif payload is not None:
            self.text = json.dumps(payload)
        else:
            self.text = "not json"

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.exceptions.HTTPError(response=self)

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


def _ok(assets, total=None):
    data = {"assets": assets}
    if total is not None:
        data["total"] = total
    return {"code": 0, "message": "", "data": data}


def _patch_get(monkeypatch, resp, seen=None):
    monkeypatch.setattr(graflex, "FOFA_AUTH", "jwt-token")
    monkeypatch.setattr(graflex, "FOFA_COOKIE", "cf_clearance=abc")

    def _get(url, headers=None, params=None, timeout=None, **k):
        if seen is not None:
            seen.append((url, headers or {}, params or {}))
        return resp

    monkeypatch.setattr(requests, "get", _get)


def test_success_parses_assets_and_sends_auth(monkeypatch):
    run_ts = "test_fofa_ok_%d" % os.getpid()
    seen = []
    payload = _ok([
        {"host": "9.9.9.9:11434", "ip": "9.9.9.9", "port": 11434},
        {"host": "8.8.8.8:7860", "ip": "8.8.8.8", "port": 7860},
    ], total=2)
    _patch_get(monkeypatch, _Resp(200, payload), seen=seen)
    try:
        hosts = graflex._fetch_web(False, "ollama", 'app="ollama"',
                                   run_ts=run_ts, pname="ollama")
        assert hosts == [
            {"service": "ollama", "host": "9.9.9.9:11434", "site": "fofa"},
            {"service": "ollama", "host": "8.8.8.8:7860", "site": "fofa"},
        ]
        assert len(seen) == 1
        url, headers, params = seen[0]
        # hits the JSON API, carries the JWT + app_id
        assert "api.fofa.info" in url
        assert headers.get("authorization") == "jwt-token"
        assert params.get("app_id")
    finally:
        shutil.rmtree(os.path.join("/tmp/graflex", run_ts), ignore_errors=True)


def test_scheme_urls_normalised_to_host_port(monkeypatch):
    # The API returns `host` as a bare ip:port for some assets but a scheme URL for
    # web assets ("https://ip:port", or "https://name" with no port). These must be
    # normalised to bare host:port (scheme stripped, port derived) — the shape the
    # check phase and dedup expect — exactly as the old HTML scrape did.
    run_ts = "test_fofa_url_%d" % os.getpid()
    payload = _ok([
        {"host": "https://15.240.226.149:4433", "ip": "15.240.226.149", "port": 4433},
        {"host": "https://dash.example.com", "ip": "1.2.3.4", "port": 443},
    ])
    _patch_get(monkeypatch, _Resp(200, payload))
    try:
        hosts = graflex._fetch_web(False, "ollama", 'app="ollama"',
                                   run_ts=run_ts, pname="ollama")
        assert [h["host"] for h in hosts] == ["15.240.226.149:4433", "dash.example.com:443"]
    finally:
        shutil.rmtree(os.path.join("/tmp/graflex", run_ts), ignore_errors=True)


def test_empty_results_is_clean_empty(monkeypatch):
    # code 0 + no assets is a definitively-empty query, not a parse failure: [].
    run_ts = "test_fofa_empty_%d" % os.getpid()
    _patch_get(monkeypatch, _Resp(200, _ok([], total=0)))
    try:
        assert graflex._fetch_web(False, "ollama", 'app="ollama"',
                                  run_ts=run_ts, pname="ollama") == []
    finally:
        shutil.rmtree(os.path.join("/tmp/graflex", run_ts), ignore_errors=True)


def test_token_invalid_hard_stops(monkeypatch):
    # code -23 "Token invalid" = dead creds — hard stop the whole run (exit 3),
    # the JSON analogue of the old logged-out `login-button` check.
    run_ts = "test_fofa_badtoken_%d" % os.getpid()
    _patch_get(monkeypatch, _Resp(200, {"code": -23, "message": "[-23] Token invalid", "data": ""}))
    try:
        with pytest.raises(SystemExit) as ei:
            graflex._fetch_web(False, "ollama", 'app="ollama"', run_ts=run_ts, pname="ollama")
        assert ei.value.code == 3
    finally:
        shutil.rmtree(os.path.join("/tmp/graflex", run_ts), ignore_errors=True)


def test_rate_limit_retries_then_soft_gives_up(monkeypatch):
    # code 45012 "API request frequency out of limit" = throttle: retry with
    # backoff, then drop THIS query (None) — never hard-stop, never hang.
    run_ts = "test_fofa_45012_%d" % os.getpid()
    slept = []
    monkeypatch.setattr(graflex.time, "sleep", lambda s: slept.append(s))
    _patch_get(monkeypatch, _Resp(200, {"code": 45012,
               "message": "[45012] API request frequency out of limit", "data": ""}))
    try:
        assert graflex._fetch_web(False, "ollama", 'app="ollama"',
                                  run_ts=run_ts, pname="ollama") is None
        assert slept, "expected throttle backoff before giving up"
    finally:
        shutil.rmtree(os.path.join("/tmp/graflex", run_ts), ignore_errors=True)


def test_unknown_api_error_soft_none(monkeypatch):
    # Any other non-zero code is a soft drop of this query (resumable), not a stop.
    run_ts = "test_fofa_err_%d" % os.getpid()
    _patch_get(monkeypatch, _Resp(200, {"code": 820000, "message": "something new", "data": ""}))
    try:
        assert graflex._fetch_web(False, "ollama", 'app="ollama"',
                                  run_ts=run_ts, pname="ollama") is None
    finally:
        shutil.rmtree(os.path.join("/tmp/graflex", run_ts), ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
