"""A check run with NO -i must pin ONE session id, not a fresh per-second one.

`_save_check_snapshot` writes each host's probe snapshot under
/tmp/graflex/{_RUN_TS}/check/, falling back to `datetime.now(...%S)` when `_RUN_TS`
is unset. So an entry point that never pins `_RUN_TS` makes every snapshot write
recompute the timestamp to the current SECOND — a brand-new directory each second of
a multi-second run, instead of one session dir. `_check_all` pins a stable id even
without -i; `check_stdin` and `_check_working` did not. These lock in that they do.

`uv run pytest graflex/tests/test_check_session_pinned.py -q`
"""
import asyncio
import io

import graflex
from graflex import hoststore


def _stub_probes(monkeypatch):
    monkeypatch.setattr(graflex, "_RUN_TS", None, raising=False)
    monkeypatch.setattr(graflex, "export", lambda *a, **k: None)

    async def fake_check_hosts(*a, **k):
        return None

    async def fake_doorknock(*a, **k):
        return {"error": "stub"}, None   # fail fast, no network

    monkeypatch.setattr(graflex, "_check_hosts", fake_check_hosts)
    monkeypatch.setattr(graflex, "_doorknock", fake_doorknock)


def test_check_stdin_pins_one_session_without_id(tmp_path, monkeypatch):
    conn = hoststore.connect(str(tmp_path / "g.db"))
    monkeypatch.setattr(graflex, "_HOSTSTORE", conn, raising=False)
    monkeypatch.setattr(graflex, "_import_if_empty", lambda *a, **k: None)
    _stub_probes(monkeypatch)
    monkeypatch.setattr("sys.stdin", io.StringIO("1.2.3.4:11434\n"))

    graflex.check_stdin(service="ollama", check_timeout=1, workers=1, session=None)

    assert graflex._RUN_TS_RE.match(graflex._RUN_TS or ""), \
        f"check_stdin left _RUN_TS unpinned ({graflex._RUN_TS!r}) — snapshots scatter per-second"


def test_check_working_pins_one_session_without_id(tmp_path, monkeypatch):
    conn = hoststore.connect(str(tmp_path / "g.db"))
    monkeypatch.setattr(graflex, "_HOSTSTORE", conn, raising=False)
    monkeypatch.setattr(graflex, "CACHE_DIR", str(tmp_path), raising=False)
    # One working host, checked long ago so it clears the 1-hour collision cutoff.
    graflex._store_record("ollama", "9.9.9.9:11434", "working",
                          {"host": "9.9.9.9:11434", "models": ["m"], "checked": "2000-01-01T00:00:00+00:00"})
    _stub_probes(monkeypatch)

    asyncio.run(graflex._check_working("ollama", name="ollama", check_timeout=1, workers=1, session=None))

    assert graflex._RUN_TS_RE.match(graflex._RUN_TS or ""), \
        f"_check_working left _RUN_TS unpinned ({graflex._RUN_TS!r}) — snapshots scatter per-second"


def test_run_ts_pins_once_and_is_stable(monkeypatch):
    # The floor under every caller: the first write fixes ONE session id and every later
    # write in the run reuses it — never a fresh per-second directory.
    monkeypatch.setattr(graflex, "_RUN_TS", None, raising=False)
    first = graflex._run_ts()
    assert graflex._RUN_TS_RE.match(first), f"not a 14-digit session id: {first!r}"
    assert graflex._run_ts() == first          # a later call in the same run reuses it
    assert graflex._RUN_TS == first            # and it is pinned on the module global


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-v"]))
