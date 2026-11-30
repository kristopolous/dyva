"""Gradio /config summary — `uv run pytest graflex/tests/test_gradio_summary.py`.

A Gradio app's /config lists typed `components` (audio/textbox/image/…) and `dependencies`
(callable endpoints referencing component ids by `inputs`/`outputs`). The endpoint NAME is
arbitrary (`process_audio`, `predict`, `run`), so what identifies what an app DOES — and what
dyva needs to actually call it — is the component-type SIGNATURE of each endpoint:
`in=[audio] out=[textbox]` is ASR no matter what it's named. `_gradio_summary` records that
signature (plus the non-primary inputs' default values, so the caller can fill them) alongside
the existing title/labels/api_names it already kept.

Fixtures mirror a real host observed 2026-11-28 (st.glowmonsterz.top, Faster-Whisper, gradio 6).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
import graflex   # noqa: E402


# Real shape: an audio-in -> textbox+file-out Whisper app, plus inputless UI deps.
CONFIG_ASR = {
    "title": "Faster-Whisper",
    "version": "6.10.0",
    "components": [
        {"id": 10, "type": "audio", "props": {"label": "Upload audio"}},
        {"id": 4, "type": "dropdown", "props": {"label": "Model", "value": "faster-whisper-small"}},
        {"id": 5, "type": "dropdown", "props": {"label": "Language", "value": "auto"}},
        {"id": 6, "type": "radio", "props": {"label": "Device", "value": "GPU (CUDA)"}},
        {"id": 7, "type": "dropdown", "props": {"label": "Precision", "value": "int8_float16"}},
        {"id": 13, "type": "textbox", "props": {"label": "Result"}},
        {"id": 14, "type": "file", "props": {"label": "SRT"}},
        {"id": 15, "type": "file", "props": {"label": "TXT"}},
        {"id": 20, "type": "button", "props": {"value": "Reset"}},
    ],
    "dependencies": [
        {"api_name": "process_audio", "inputs": [10, 4, 5, 6, 7], "outputs": [13, 14, 15]},
        {"api_name": "reset", "inputs": [], "outputs": [20]},          # inputless UI -> dropped
        {"api_name": "js_fn", "inputs": [], "outputs": []},            # no-op -> dropped
        {"api_name": None, "inputs": [10], "outputs": [13]},           # unnamed -> dropped
    ],
}


def test_summary_records_endpoint_signature():
    s = graflex._gradio_summary(CONFIG_ASR)
    eps = {e["api_name"]: e for e in s["endpoints"]}
    assert "process_audio" in eps
    ep = eps["process_audio"]
    assert ep["in"] == ["audio", "dropdown", "dropdown", "radio", "dropdown"]
    assert ep["out"] == ["textbox", "file", "file"]
    # non-primary inputs carry their defaults so the caller can fill the form; the audio
    # slot's default is None (the caller supplies the clip there).
    assert ep["in_defaults"] == [None, "faster-whisper-small", "auto", "GPU (CUDA)", "int8_float16"]


def test_summary_skips_inputless_and_unnamed_endpoints():
    s = graflex._gradio_summary(CONFIG_ASR)
    names = [e["api_name"] for e in s["endpoints"]]
    assert names == ["process_audio"]            # reset/js_fn (inputless) and unnamed are noise


def test_summary_keeps_backcompat_fields():
    # the feed records + the existing keyword _classify_gradio still read these.
    s = graflex._gradio_summary(CONFIG_ASR)
    assert s["title"] == "Faster-Whisper"
    assert s["version"] == "6.10.0"
    assert s["n_components"] == 9
    assert "Upload audio" in s["labels"]
    assert "process_audio" in s["api_names"]


def test_summary_modality_distinguishes_asr_from_tts():
    # the whole point: direction splits what the "audio" keyword bucket can't.
    tts = {
        "title": "Coqui TTS", "version": "4.44.0",
        "components": [
            {"id": 1, "type": "textbox", "props": {"label": "Text"}},
            {"id": 2, "type": "audio", "props": {"label": "Output"}},
        ],
        "dependencies": [{"api_name": "tts", "inputs": [1], "outputs": [2]}],
    }
    asr_ep = graflex._gradio_summary(CONFIG_ASR)["endpoints"][0]
    tts_ep = graflex._gradio_summary(tts)["endpoints"][0]
    assert asr_ep["in"][0] == "audio" and asr_ep["out"][0] == "textbox"   # ASR
    assert tts_ep["in"][0] == "textbox" and tts_ep["out"][0] == "audio"   # TTS
