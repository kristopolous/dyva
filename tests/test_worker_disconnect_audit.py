"""A client disconnect is its own terminal state in the worker audit trail —
`uv run pytest tests/test_worker_disconnect_audit.py -q`.

When the client drops the connection before the answer is delivered, the worker found a
host (so `found` is set) but streamed nothing. The old `_unregister_worker` inferred
`ok = found is not None` → the job was logged as a plain "completed" success with a blank
model, indistinguishable from a real answer. The audit trail must record it as what it
was: `_mark_worker_disconnected` flags it, `ok` becomes False, the job record's outcome is
"client_disconnected", and it is NOT counted as a stall (it DID place a host).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dyva   # noqa: E402


def _base_worker(wid):
    return {"wid": wid, "model": "qwen4", "model_query": "qwen4", "started": 1000.0,
            "checked": 4, "total": 276, "found": 1013.0, "host": "http://h:8000",
            "race": [{"host": "http://h:8000", "outcome": "accepted"}],
            "race_cand": 276, "race_tried": 4, "race_spent": False}


def _run_unregister(monkeypatch, wid, worker):
    recorded = []
    monkeypatch.setattr(dyva, "_write_worker_job", lambda rec: recorded.append(rec))
    monkeypatch.setattr(dyva, "_trim_done_workers", lambda: None)
    async def _noop():
        return None
    monkeypatch.setattr(dyva, "_broadcast_workers", _noop)
    dyva._workers[wid] = worker
    try:
        import asyncio
        asyncio.run(dyva._unregister_worker(wid))
        return recorded[0], dyva._workers[wid]
    finally:
        dyva._workers.pop(wid, None)


def test_mark_worker_disconnected_sets_flag():
    dyva._workers["w-flag"] = {"wid": "w-flag"}
    try:
        dyva._mark_worker_disconnected("w-flag")
        assert dyva._workers["w-flag"]["disconnected"] is True
    finally:
        dyva._workers.pop("w-flag", None)
    # No-op (no raise) for an unknown wid.
    dyva._mark_worker_disconnected("nope")


def test_disconnect_logs_client_disconnected_not_completed(monkeypatch):
    w = _base_worker("w-disc")
    w["disconnected"] = True
    rec, frozen = _run_unregister(monkeypatch, "w-disc", w)
    assert frozen["ok"] is False                       # a dropped client is not a success
    assert rec["outcome"] == "client_disconnected"
    assert rec["won"] is False
    # It placed a host, so it is NOT a stall even though ok is now False.
    assert rec["stalled"] is False


def test_normal_found_worker_still_completes(monkeypatch):
    w = _base_worker("w-ok")                           # no disconnected flag
    rec, frozen = _run_unregister(monkeypatch, "w-ok", w)
    assert frozen["ok"] is True
    assert rec["outcome"] == "completed"
    assert rec["won"] is True


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-v"]))
