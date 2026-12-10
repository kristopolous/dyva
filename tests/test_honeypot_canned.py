"""Canned generic-assistant replies to the smoke probe are honeypots — pytest.

The #000000 smoke asks for a one-word colour. A host that answers with generic assistant
boilerplate ("I'm a helpful AI assistant… how can I assist you today?") or canned filler is
ignoring the question — a honeypot. These used to fall through honeypot_detect to 'maybe'
(no routing effect), so they were re-probed forever. honeypot_detect (patterns are data in
honeypot-responses.json) must catch them, so the machine is condemned host-wide. This only
ever runs on replies that ALREADY failed the colour match, so a real "black" is never at risk.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dyva   # noqa: E402

CANNED = [
    "I'm a helpful AI assistant. I can help you with a wide range of tasks including answering "
    "questions, writing, analysis, and more. How can I assist you today?",
    "I'm a helpful AI assistant. I can help you with a wide range of tasks",
    "Sure. In short: check the inputs, check the permissions, check the versions. Nine times out "
    "of ten the answer is in one of those three. If all three look right,",
]


def test_canned_assistant_replies_are_flagged():
    dyva._honeypot_res = None     # reload the (updated) patterns
    for reply in CANNED:
        assert dyva.honeypot_detect(reply), f"not caught: {reply!r}"


def test_a_real_colour_answer_is_not_flagged():
    dyva._honeypot_res = None
    for reply in ["black", "The color is black.", "Black — #000000 is pure black."]:
        assert not dyva.honeypot_detect(reply), f"false positive: {reply!r}"


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-v"]))
