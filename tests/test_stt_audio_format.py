"""STT accepts whatever audio the client sends — pytest.

A browser mic records webm/opus; users drop m4a, flac, ogg. The audio-input-LLM transport (OpenAI
`input_audio`) is picky about container, so the transcriptions handler normalizes to wav with
ffmpeg before the race ("convert if we can" — no ffmpeg or already-wav leaves the bytes alone).
`_audio_src_ext` derives the ffmpeg hint from the upload's filename, falling back to its
content-type, so the transcoder is pointed at the right container.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dyva   # noqa: E402


def test_ext_prefers_filename():
    assert dyva._audio_src_ext("recording.webm", "audio/webm;codecs=opus") == "webm"
    assert dyva._audio_src_ext("clip.MP3", "") == "mp3"
    assert dyva._audio_src_ext("Voice.FLAC", "audio/mpeg") == "flac"   # filename wins over ctype


def test_ext_falls_back_to_content_type():
    assert dyva._audio_src_ext("", "audio/ogg") == "ogg"
    assert dyva._audio_src_ext("blob", "audio/webm") == "webm"          # no extension on name
    assert dyva._audio_src_ext("", "audio/webm;codecs=opus") == "webm"   # params stripped


def test_ext_strips_x_prefix_so_x_wav_counts_as_wav():
    # audio/x-wav IS wav — mapping it to 'wav' lets the transcoder skip a needless re-encode.
    assert dyva._audio_src_ext("", "audio/x-wav") == "wav"


def test_ext_empty_when_nothing_known():
    assert dyva._audio_src_ext("", "") == ""
    assert dyva._audio_src_ext("noextension", "") == ""
    assert dyva._audio_src_ext(None, None) == ""


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-v"]))
