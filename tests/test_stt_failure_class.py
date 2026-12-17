"""STT failures are classified so the race treats hosts correctly — pytest.

Racing thousands of random hosts turns up three very different failures, and they must not be
treated alike:
  - PERMANENT: the host can never serve STT (auth-walled, no input_audio support, model-less,
    wrong/undownloaded model, vllm built without audio). "Do not race further" — mark it bad so
    it sinks to the back and drops out until the (reversible) mark ages.
  - TRANSIENT: our own upload died mid-flight (broken pipe, server disconnected). That's us, not
    the host — do NOT penalize it.
  - OTHER: a connect failure or timeout — handled by the existing unreachable/timed-out paths.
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


def test_transient_our_side_failures():
    for e in ["[Errno 32] Broken pipe", "Server disconnected", "Connection reset by peer"]:
        assert dyva._asr_fail_class(e) == "transient", e


def test_other_failures_pass_through():
    for e in ["Cannot connect to host 1.2.3.4:1234 ssl:default [Connect call failed ('1.2.3.4', 1234)]",
              "TimeoutError", "HTTP 503: queue full", ""]:
        assert dyva._asr_fail_class(e) == "other", e


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-v"]))
