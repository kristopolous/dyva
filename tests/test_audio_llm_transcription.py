"""Speech-to-text via audio-input LLMs: OpenAI /v1/audio/transcriptions -> chat.

The fish `/v1/asr` supply is tiny and usually model-less, so transcription also taps
the pool's audio-input LLMs (Qwen2.5-Omni, qwen3-omni, gemma-audio, nemotron-omni, …).
These speak the OpenAI chat dialect dyva already fronts: the audio rides as an
`input_audio` content part and the model returns the transcript as chat text. A spike
against the live pool confirmed the shape (nemotron-omni returned 'Hello.' for a clip).

These tests pin the pure pieces (model-family classifier, host discovery, preamble
strip) and the one-shot `_audio_llm_transcribe` against a fake chat host. No network.

`uv run pytest tests/test_audio_llm_transcription.py -q`
"""
import asyncio
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dyva   # noqa: E402


# --- model-family classifier -----------------------------------------------

def test_audio_llm_model_matches_known_families():
    for name in ("Qwen2.5-Omni-7B", "qwen3-omni-30b-a3b-instruct", "gemma-audio",
                 "nvidia/nemotron-3-nano-omni", "Qwen2-Audio-7B-Instruct",
                 "fixie-ai/ultravox-v0_5", "Voxtral-Mini-3B"):
        assert dyva._is_audio_llm_model(name), name


def test_audio_llm_model_rejects_plain_and_embedding_models():
    for name in ("qwen3:8b", "llama3.3:70b", "mistral-small",
                 "jina-embeddings-v5-omni-nano-retrieval",   # "omni" but an embedder
                 "bge-reranker-omni", ""):
        assert not dyva._is_audio_llm_model(name), name


def test_audio_llm_model_handles_non_str():
    assert dyva._is_audio_llm_model(None) is False


# --- host discovery ---------------------------------------------------------

def _seed(monkeypatch, servers):
    monkeypatch.setattr(dyva, "load_servers", lambda: servers)


def test_find_audio_llm_hosts_picks_llm_services_with_audio_models(monkeypatch):
    _seed(monkeypatch, [
        {"service": "lmstudio", "server": "http://a:1234", "models": ["qwen2.5-omni-7b"]},   # in
        {"service": "llama.cpp", "server": "http://b:8080", "models": ["Qwen2.5-Omni-7B"]},  # in
        {"service": "ollama", "server": "http://c:11434", "models": ["qwen3:8b"]},           # plain -> out
        {"service": "fish", "server": "http://d:8080", "models": ["fish"]},                  # not an LLM svc -> out
        {"service": "vllm", "server": "http://e:8000",
         "models": ["jina-embeddings-v5-omni-nano-retrieval"]},                              # embedder -> out
    ])
    pairs = dyva._find_audio_llm_hosts()
    assert ("http://a:1234", "qwen2.5-omni-7b") in pairs
    assert ("http://b:8080", "Qwen2.5-Omni-7B") in pairs
    assert [h for (h, _m) in pairs] == ["http://a:1234", "http://b:8080"]


def test_find_audio_llm_hosts_synthesizes_url_from_host(monkeypatch):
    _seed(monkeypatch, [
        {"service": "vllm", "host": "x:8000", "models": ["nvidia/nemotron-3-nano-omni"]},
    ])
    assert dyva._find_audio_llm_hosts() == [("http://x:8000", "nvidia/nemotron-3-nano-omni")]


# --- preamble strip ---------------------------------------------------------

def test_strip_preamble_removes_lead_in_and_quotes():
    assert dyva._strip_transcript_preamble("Sure, here's the transcription: hello world") == "hello world"
    assert dyva._strip_transcript_preamble("Transcript: hello") == "hello"
    assert dyva._strip_transcript_preamble('"hello world"') == "hello world"
    assert dyva._strip_transcript_preamble("  hello  ") == "hello"


def test_strip_preamble_keeps_plain_text_intact():
    assert dyva._strip_transcript_preamble("the quick brown fox") == "the quick brown fox"


# --- one-shot transcribe against a fake chat host ---------------------------

class _Resp:
    def __init__(self, status, body):
        self.status = status
        self._body = body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def read(self):
        return self._body


class _Session:
    def __init__(self, resp):
        self._resp = resp
        self.sent = None

    def post(self, url, data=None, timeout=None, headers=None):
        self.sent = {"url": url, "data": data, "headers": headers}
        return self._resp


def _chat_reply(text):
    return json.dumps({"choices": [{"message": {"role": "assistant", "content": text}}]}).encode()


def test_audio_llm_transcribe_sends_input_audio_and_returns_text():
    sess = _Session(_Resp(200, _chat_reply("Sure, here's the transcription: hello there")))
    text = asyncio.run(dyva._audio_llm_transcribe(
        sess, "http://h:8001", "qwen2.5-omni-7b", b"RIFFfakeaudio", "en"))
    assert text == "hello there"                               # preamble stripped
    assert sess.sent["url"] == "http://h:8001/v1/chat/completions"
    body = json.loads(sess.sent["data"])
    assert body["model"] == "qwen2.5-omni-7b"
    assert body["stream"] is False
    parts = body["messages"][0]["content"]
    audio = next(p for p in parts if p["type"] == "input_audio")
    assert audio["input_audio"]["format"] == "wav"
    import base64
    assert base64.b64decode(audio["input_audio"]["data"]) == b"RIFFfakeaudio"


def test_audio_llm_transcribe_raises_on_non_200():
    sess = _Session(_Resp(400, b'{"error":"content must be text or image_url"}'))
    try:
        asyncio.run(dyva._audio_llm_transcribe(sess, "http://h:8001", "m", b"x", "en"))
    except dyva._AsrError as e:
        assert "400" in str(e)
        return
    assert False, "expected _AsrError on a non-200"


def test_audio_llm_transcribe_raises_on_empty_transcript():
    sess = _Session(_Resp(200, _chat_reply("   ")))
    try:
        asyncio.run(dyva._audio_llm_transcribe(sess, "http://h:8001", "m", b"x", "en"))
    except dyva._AsrError:
        return
    assert False, "expected _AsrError on an empty transcript"
