"""Admin src_addr blacklist — `uv run pytest tests/test_src_blacklist.py -q`.

A spamming bot's client IP can be blacklisted by an admin; every request from it then gets a
random terminal "go away" HTTP status (401/403/404/410 — the codes a well-behaved bot is built
to quit on) instead of being served. The real client is _real_client_ip (leftmost
X-Forwarded-For behind the proxy); localhost is never blocked (no self-lockout), and an admin
can't blacklist the address it's calling from. An indexed sqlite table backs it; a TTL-cached
set keeps the per-request check off sqlite. No network.
"""
import asyncio
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dyva   # noqa: E402


def _db():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE src_blacklist("
                 "src TEXT PRIMARY KEY, reason TEXT, added_by TEXT, added_at REAL)")
    conn.commit()
    return conn


def _wire(monkeypatch):
    monkeypatch.setattr(dyva, "_status_db", _db(), raising=False)
    dyva.load_blacklist.cache.clear()


class _Req:
    def __init__(self, remote="9.9.9.9", xff=None, query=None, admin=True):
        self.remote = remote
        self.headers = {}
        if xff:
            self.headers["X-Forwarded-For"] = xff
        self.query = query or {}
        self._admin = admin


def _admin_ok(request):
    return request._admin


# ---- table roundtrip ----------------------------------------------------------------------

def test_add_load_remove_roundtrip(monkeypatch):
    _wire(monkeypatch)
    assert dyva.load_blacklist() == set()
    dyva.add_to_blacklist("1.2.3.4", reason="spam bot", by="5.5.5.5")
    assert "1.2.3.4" in dyva.load_blacklist()
    dyva.remove_from_blacklist("1.2.3.4")
    assert "1.2.3.4" not in dyva.load_blacklist()


# ---- middleware enforcement ---------------------------------------------------------------

def _run_mw(monkeypatch, req):
    served = {"hit": False}

    async def handler(request):
        served["hit"] = True
        return dyva.web.Response(text="served", status=200)

    resp = asyncio.run(dyva._blacklist_mw(req, handler))
    return resp, served["hit"]


def test_blacklisted_src_gets_goaway_code_and_not_served(monkeypatch):
    _wire(monkeypatch)
    dyva.add_to_blacklist("6.6.6.6")
    resp, served = _run_mw(monkeypatch, _Req(remote="6.6.6.6"))
    assert served is False
    assert resp.status in dyva._GOAWAY_CODES
    assert resp.status in (401, 403, 404, 410)


def test_non_blacklisted_src_passes_through(monkeypatch):
    _wire(monkeypatch)
    dyva.add_to_blacklist("6.6.6.6")
    resp, served = _run_mw(monkeypatch, _Req(remote="7.7.7.7"))
    assert served is True and resp.status == 200


def test_blacklist_keys_on_xff_not_proxy_peer(monkeypatch):
    # Behind the proxy the peer is always 127.0.0.1; the real client is the leftmost XFF hop.
    _wire(monkeypatch)
    dyva.add_to_blacklist("8.8.8.8")
    resp, served = _run_mw(monkeypatch, _Req(remote="127.0.0.1", xff="8.8.8.8, 127.0.0.1"))
    assert served is False and resp.status in dyva._GOAWAY_CODES


def test_localhost_is_never_blocked(monkeypatch):
    # Even if 127.0.0.1 somehow lands in the table, the operator/dashboard on the box passes.
    _wire(monkeypatch)
    dyva.add_to_blacklist("127.0.0.1")
    resp, served = _run_mw(monkeypatch, _Req(remote="127.0.0.1"))
    assert served is True and resp.status == 200


# ---- admin endpoints ----------------------------------------------------------------------

def test_block_src_requires_admin(monkeypatch):
    _wire(monkeypatch)
    monkeypatch.setattr(dyva, "_is_admin", lambda r: False)
    resp = asyncio.run(dyva.handle_block_src(_Req(query={"src": "1.1.1.1"}, admin=False)))
    assert resp.status == 403
    assert "1.1.1.1" not in dyva.load_blacklist()


def test_block_src_adds_entry(monkeypatch):
    _wire(monkeypatch)
    monkeypatch.setattr(dyva, "_is_admin", _admin_ok)
    resp = asyncio.run(dyva.handle_block_src(
        _Req(remote="5.5.5.5", query={"src": "1.1.1.1", "reason": "spam"})))
    assert resp.status == 200
    assert "1.1.1.1" in dyva.load_blacklist()


def test_block_src_refuses_own_address(monkeypatch):
    # The classic self-lockout: a remote admin behind the proxy must not blacklist its own IP.
    _wire(monkeypatch)
    monkeypatch.setattr(dyva, "_is_admin", _admin_ok)
    resp = asyncio.run(dyva.handle_block_src(
        _Req(remote="127.0.0.1", xff="3.3.3.3", query={"src": "3.3.3.3"})))
    assert resp.status == 400
    assert "3.3.3.3" not in dyva.load_blacklist()


def test_unblock_src_removes_entry(monkeypatch):
    _wire(monkeypatch)
    monkeypatch.setattr(dyva, "_is_admin", _admin_ok)
    dyva.add_to_blacklist("2.2.2.2")
    resp = asyncio.run(dyva.handle_unblock_src(_Req(query={"src": "2.2.2.2"})))
    assert resp.status == 200
    assert "2.2.2.2" not in dyva.load_blacklist()


# ---- worker record carries src ------------------------------------------------------------

def test_worker_snapshot_exposes_src(monkeypatch):
    monkeypatch.setattr(dyva, "_workers", {}, raising=False)

    async def go():
        wid = await dyva._register_worker("m", 1, lambda: None, src="4.4.4.4")
        return wid
    asyncio.run(go())
    snap = dyva._worker_snapshot()
    assert any(w.get("src") == "4.4.4.4" for w in snap)


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-v"]))
