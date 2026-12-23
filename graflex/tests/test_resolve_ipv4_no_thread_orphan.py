"""_resolve_ipv4 must not leave a joinable DNS thread behind.

The directip fallback resolves a hostname to its first IPv4. The old implementation ran
loop.getaddrinfo on the default ThreadPoolExecutor and, having no async cancel, ABANDONED
the lookup on timeout — leaving a blocked, non-daemon thread that asyncio.run's
shutdown_default_executor() then JOINED at the end of the run. That is the check-new /
check-stdin "hang at the end of the list". The fix resolves via aiohttp.AsyncResolver
(aiodns/c-ares), which is genuinely cancellable, so a timed-out lookup is cancelled and
no joinable thread survives. These pin the behavior without touching the network.
"""
import asyncio
import os
import socket
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
import graflex   # noqa: E402


class _FakeResolver:
    """Stand-in for aiohttp.AsyncResolver: records it was used, returns a fixed A record."""
    used = False
    closed = False

    def __init__(self, *a, **k):
        type(self).used = True

    async def resolve(self, host, port=0, family=socket.AF_INET):
        return [{"hostname": host, "host": "203.0.113.7", "port": port,
                 "family": socket.AF_INET, "proto": 0, "flags": 0}]

    async def close(self):
        type(self).closed = True


def test_resolve_ipv4_uses_async_resolver_not_getaddrinfo(monkeypatch):
    _FakeResolver.used = _FakeResolver.closed = False
    monkeypatch.setattr(graflex.aiohttp, "AsyncResolver", _FakeResolver)

    # loop.getaddrinfo is the orphan source — it must NOT be called.
    def _boom(*a, **k):
        raise AssertionError("_resolve_ipv4 used loop.getaddrinfo (the thread-orphan path)")
    monkeypatch.setattr(graflex.socket, "getaddrinfo", _boom, raising=False)

    before = {t for t in threading.enumerate() if not t.daemon}
    ip = asyncio.run(graflex._resolve_ipv4("some-host.example", timeout=5))

    assert ip == "203.0.113.7"
    assert _FakeResolver.used is True          # resolved via AsyncResolver
    assert _FakeResolver.closed is True        # and cleaned the channel up
    after = {t for t in threading.enumerate() if not t.daemon}
    assert after <= before, f"leaked non-daemon thread(s): {after - before}"


def test_resolve_ipv4_returns_none_on_failure(monkeypatch):
    class _Fail(_FakeResolver):
        async def resolve(self, host, port=0, family=socket.AF_INET):
            raise OSError("nxdomain")
    monkeypatch.setattr(graflex.aiohttp, "AsyncResolver", _Fail)
    assert asyncio.run(graflex._resolve_ipv4("nope.invalid", timeout=5)) is None


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-v"]))
