"""Long-audio STT is chunked into overlapping windows and stitched — pytest.

A many-minute clip is too big to upload to a random pool host (broken pipe / connect timeout) and
too long for most ASR models. So dyva splits it into overlapping windows (default 30s window, 25s
step = 5s overlap so no word is lost at a cut), transcribes each via the normal race, and stitches
the transcripts back, dropping the overlap. `_stt_windows` is the window math; `_stitch_transcripts`
is the overlap-aware merge. Both are pure; the ffmpeg slice and the per-chunk race are integration.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dyva   # noqa: E402


def test_windows_short_audio_is_one_window():
    assert dyva._stt_windows(20, 30, 25) == [(0.0, 20.0)]
    assert dyva._stt_windows(30, 30, 25) == [(0.0, 30.0)]   # exactly the window


def test_windows_cover_with_overlap_and_stop_at_end():
    # 80s: 0-30, 25-55, 50-80 — the 50-80 window reaches the end, so no redundant tail.
    assert dyva._stt_windows(80, 30, 25) == [(0.0, 30.0), (25.0, 30.0), (50.0, 30.0)]


def test_windows_last_window_is_clamped():
    # 90s: the final window is shorter, still overlapping the previous by 5s (75-80).
    assert dyva._stt_windows(90, 30, 25) == [(0.0, 30.0), (25.0, 30.0), (50.0, 30.0), (75.0, 15.0)]


def test_windows_every_second_is_covered():
    # No gaps: consecutive windows overlap (next start < prev end) and the last reaches duration.
    ws = dyva._stt_windows(247, 30, 25)
    assert ws[0][0] == 0.0
    for (s0, l0), (s1, _l1) in zip(ws, ws[1:]):
        assert s1 < s0 + l0            # overlap, never a gap
    assert abs((ws[-1][0] + ws[-1][1]) - 247) < 1e-6   # last window ends exactly at duration


def test_windows_empty_for_nonpositive():
    assert dyva._stt_windows(0, 30, 25) == []
    assert dyva._stt_windows(-5, 30, 25) == []


def test_stitch_drops_word_overlap():
    a = "the quick brown fox jumps over"
    b = "brown fox jumps over the lazy dog"
    assert dyva._stitch_transcripts([a, b]) == "the quick brown fox jumps over the lazy dog"


def test_stitch_single_word_overlap():
    assert dyva._stitch_transcripts(["hello world", "world of warcraft"]) == "hello world of warcraft"


def test_stitch_no_overlap_concatenates():
    assert dyva._stitch_transcripts(["a b c", "d e f"]) == "a b c d e f"


def test_stitch_overlap_is_punctuation_and_case_insensitive():
    # The two chunks were transcribed by different hosts, so casing/punctuation at the seam differ.
    assert dyva._stitch_transcripts(["see the fox.", "Fox. then it ran"]) == "see the fox. then it ran"


def test_stitch_skips_empty_chunks():
    assert dyva._stitch_transcripts(["", "hello there", ""]) == "hello there"
    assert dyva._stitch_transcripts([]) == ""
    assert dyva._stitch_transcripts(["only one"]) == "only one"


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-v"]))
