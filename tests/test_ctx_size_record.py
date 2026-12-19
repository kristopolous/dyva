"""Recording the two size signals — pytest (`uv run pytest tests/test_ctx_size_record.py`).

  - account_tokens records max_ok on success (incl. the OpenAI prompt_est fallback);
  - a host-reported context ceiling is recorded via mark_ctx_limit;
  - a later success at that size clears the recorded ceiling (existing clear_ctx_limit
    covers it).

A 0-char done_reason='length' drop used to ALSO lower ctx_limit (mark_overflow), but that
inferred ceiling pinned hosts below their own proven max_ok and deadlocked against the fit
filter (the host was then excluded from the races whose success would have cleared it), so
it was removed — the drop now only tallies empty_length and fails the host over for that
one request.

In-memory host_status; account_tokens' tps/broadcast tail is stubbed to no-ops.
"""
import asyncio
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dyva   # noqa: E402

H, M, WID = "http://h:1", "m", "w1"


def _db():
    conn = sqlite3.connect(":memory:")
    conn.execute("""CREATE TABLE host_status(host TEXT, model TEXT, state TEXT,
      max_ok INTEGER, ctx_limit INTEGER, is_query INTEGER DEFAULT 0, deleted_at TEXT,
      PRIMARY KEY(host,model))""")
    conn.commit()
    return conn


def _ctx_limit(conn):
    return conn.execute("SELECT ctx_limit FROM host_status WHERE host=? AND model=?", (H, M)).fetchone()


def _quiet_tail(monkeypatch, usage, openai, workers):
    monkeypatch.setattr(dyva, "_usage_of", lambda obj: usage)
    monkeypatch.setattr(dyva, "speaks_openai", lambda host: openai)
    monkeypatch.setattr(dyva, "mark_worker_tokens", lambda *a, **k: None)
    monkeypatch.setattr(dyva, "record_perf", lambda *a, **k: None)
    monkeypatch.setattr(dyva, "_write_stat", lambda *a, **k: None)
    monkeypatch.setattr(dyva, "_workers", workers, raising=False)
    async def _anoop(*a, **k):
        return None
    monkeypatch.setattr(dyva, "_broadcast_workers", _anoop)
    monkeypatch.setattr(dyva, "broadcast_activity", _anoop)


def test_account_success_records_max_ok(monkeypatch):
    conn = _db()
    monkeypatch.setattr(dyva, "_status_db", conn, raising=False)
    _quiet_tail(monkeypatch, usage=(70000, 100), openai=False, workers={WID: {}})
    asyncio.run(dyva.account_tokens(WID, H, M, {}, None))
    assert dyva._load_max_ok()[(H, M)] == 70000


def test_openai_dialect_uses_prompt_est(monkeypatch):
    conn = _db()
    monkeypatch.setattr(dyva, "_status_db", conn, raising=False)
    _quiet_tail(monkeypatch, usage=(None, None), openai=True, workers={WID: {"prompt_est": 70000}})
    asyncio.run(dyva.account_tokens(WID, H, M, {}, None))
    assert dyva._load_max_ok()[(H, M)] == 70000


def test_reported_ceiling_is_recorded(monkeypatch):
    # A host that REPORTED its window in a 400 (mark_ctx_limit) is a trustworthy signal,
    # unlike the removed 0-char-length inference — record it.
    conn = _db()
    monkeypatch.setattr(dyva, "_status_db", conn, raising=False)
    dyva.mark_ctx_limit(H, M, 32768)
    assert _ctx_limit(conn)[0] == 32768


def test_no_inferred_overflow_writer(monkeypatch):
    # The 0-char-length cutoff must no longer be able to persist a ctx_limit at all: the
    # inferred-ceiling writer was removed so it can't pin a host below its proven max_ok.
    assert not hasattr(dyva, "mark_overflow")


def test_truncated_success_does_not_record_max_ok(monkeypatch):
    # Ollama dialect, prompt filled the window (p >= num_ctx) => head-truncated, NOT proof the
    # host handled a prompt that size. Must not be recorded as max_ok (would mis-promote it).
    conn = _db()
    monkeypatch.setattr(dyva, "_status_db", conn, raising=False)
    _quiet_tail(monkeypatch, usage=(70000, 5), openai=False, workers={WID: {}})
    asyncio.run(dyva.account_tokens(WID, H, M, {}, 70000))   # num_ctx == p == 70000 -> truncated
    assert (H, M) not in dyva._load_max_ok()


def test_success_clears_recorded_ceiling(monkeypatch):
    conn = _db()
    monkeypatch.setattr(dyva, "_status_db", conn, raising=False)
    dyva.mark_ctx_limit(H, M, 100000)
    _quiet_tail(monkeypatch, usage=(100000, 10), openai=False, workers={WID: {}})
    asyncio.run(dyva.account_tokens(WID, H, M, {}, None))
    assert _ctx_limit(conn)[0] is None
