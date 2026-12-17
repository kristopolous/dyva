"""STT failures are classified so the race treats hosts correctly — pytest.

Racing thousands of random hosts turns up two kinds of failure that must be handled very
differently:
  - PERMANENT: the host can never serve STT (auth-walled, no input_audio support, model-less,
    wrong/undownloaded model, vllm built without audio). It matches _STRUCTURAL_FAIL_RE, so add_bad
    condemns it to state='bad' and load_incompatible() HARD-excludes it until a later success.
  - OTHER: everything else — a dropped socket (broken pipe / server disconnected), a connect
    failure, a timeout, a transient 5xx. None of these is condemned; the attempt circuit-breaks a
    dead socket (soft, reversible unreachable cooldown) or soft-retries. A reversible blip must
    NEVER permanently blacklist a host, so these must not classify as 'permanent'.
`_asr_fail_class` is the pure classifier.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dyva   # noqa: E402


def test_permanent_host_incapabilities():
    for e in [
        "HTTP 400: Invalid 'content': 'content' objects must have a 'type' field that is either "
        "'text' or 'image_url'.",
        "HTTP 500: Please install vllm[audio] for audio support",
        "HTTP 500: 'ModelManager' object has no attribute 'asr_model'",
        'HTTP 400: Invalid model identifier "nvidia/nemotron-3-nano-omni". Please specify a valid '
        "downloaded model",
        "HTTP 401: Missing or malformed Authorization header ... invalid_api_key",
        "HTTP 403: Forbidden Authorization failed",
    ]:
        assert dyva._asr_fail_class(e) == "permanent", e


def test_connection_failures_are_not_permanent():
    # Dropped sockets, connect failures and timeouts are reversible — they must NOT be condemned as
    # permanent (that would hard-blacklist the host). They take the soft circuit-break / retry path.
    for e in ["[Errno 32] Broken pipe", "Server disconnected", "Connection reset by peer",
              "Cannot connect to host 1.2.3.4:1234 ssl:default [Connect call failed ('1.2.3.4', 1234)]",
              "TimeoutError", "HTTP 503: queue full", ""]:
        assert dyva._asr_fail_class(e) == "other", e


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-v"]))
