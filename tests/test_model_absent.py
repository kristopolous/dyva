"""A host is NEVER marked bad for what a client sent it — pytest
(`uv run pytest tests/test_model_absent.py`).

A 404 means the host ANSWERED: it is up and reachable, it just does not have the model
the router asked it for (unloaded / renamed / a stale routing row, or the wrong endpoint).
A down host never 404s — it refuses the connection or times out. So a 404 is always a
routing/request mismatch caused by what WE sent, never a host-health signal. It must SKIP
with no reputation penalty — the same family as "does not support chat/tools" — otherwise
one misrouted request walks the pool marking healthy hosts bad.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dyva   # noqa: E402


def test_404_is_model_absent():
    assert dyva._is_model_absent(404, 'model "hf.co/.../fastino_GLiDE-9B.gguf" not found') is True
    assert dyva._is_model_absent(404, '{"error":"model \'nimble-v3:latest\' not found"}') is True
    # A bare 404 (wrong endpoint — the host doesn't speak this API) is still the host
    # answering "that isn't here", not a health failure: skip, don't penalise.
    assert dyva._is_model_absent(404, "404 page not found") is True


def test_non_404_is_not_model_absent():
    # Genuine host failures still penalise/soft-fail elsewhere — this recognizer is 404-only.
    assert dyva._is_model_absent(500, "llama-server process has terminated") is False
    assert dyva._is_model_absent(502, "<html>502 Bad Gateway</html>") is False
    assert dyva._is_model_absent(200, "ok") is False
    assert dyva._is_model_absent(400, "bad request") is False


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-v"]))
