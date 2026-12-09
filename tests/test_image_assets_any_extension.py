"""Gallery images with a non-PNG extension — serve / thumbnail / delete — pytest.

The chat `web` tool downloads a picture off the web into the SAME on-disk store the
generated-image gallery reads (_web_save_image), keeping the image's real extension:
a squarespace image lands as `.webp`, another as `.jpg`. But the three gallery
handlers were written when every file was a `.png`:

  - handle_image_file   served nothing but `*.png`           -> 404 on the full view
  - handle_image_thumb  remapped `{name}.webp` -> `{base}.png` -> 404 broken thumbnail
  - handle_image_delete  rejected a non-`.png` name as "bad name" (400)

so a `.webp`/`.jpg` web image showed a broken thumbnail AND could not be removed with
the gallery's X button ("I can't get rid of them"). These pin the fix: every image
extension the store can hold is served, thumbnailed and deletable, while non-image
names (history.json, a stray .txt) are still refused.
"""
import asyncio
import json
import os
import sys

from aiohttp import web

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dyva   # noqa: E402


class _Req:
    def __init__(self, match=None, query=None):
        self.match_info = match or {}
        self.query = query or {}
        self.app = {}


def _store(tmp_path, monkeypatch):
    """Point the image store at a temp dir and seed one web-saved .webp, one .jpg and
    one generated .png, each with a history entry (model 'web' for the fetched ones)."""
    img = tmp_path / "images"
    img.mkdir()
    (img / "thumbs").mkdir()
    monkeypatch.setattr(dyva, "IMG_DIR", str(img))
    monkeypatch.setattr(dyva, "THUMB_DIR", str(img / "thumbs"))
    monkeypatch.setattr(dyva, "IMG_HISTORY_FILE", str(img / "history.json"))
    files = {"sq.webp": b"RIFF....WEBPfake", "map.jpg": b"\xff\xd8\xff\xe0jpeg",
             "gen.png": b"\x89PNG\r\n\x1a\nfake"}
    for name, raw in files.items():
        (img / name).write_bytes(raw)
    hist = [{"file": "sq.webp", "host": "", "model": "web", "prompt": "https://x/y.webp"},
            {"file": "map.jpg", "host": "", "model": "web", "prompt": "https://x/y.jpg"},
            {"file": "gen.png", "host": "h", "model": "sd", "prompt": "a cat"}]
    (img / "history.json").write_text(json.dumps(hist))
    return img


def _is404(resp):
    return isinstance(resp, web.Response) and resp.status == 404


# ---- delete: the X button must work for any image extension ----------------

def test_delete_removes_a_webp_file_and_its_history_entry(tmp_path, monkeypatch):
    img = _store(tmp_path, monkeypatch)
    resp = asyncio.run(dyva.handle_image_delete(_Req(query={"name": "sq.webp"})))
    assert json.loads(resp.text) == {"removed": True}
    assert not (img / "sq.webp").exists()                       # file gone
    files = [e["file"] for e in json.loads((img / "history.json").read_text())]
    assert "sq.webp" not in files and "gen.png" in files        # only that entry dropped


def test_delete_removes_a_jpg(tmp_path, monkeypatch):
    img = _store(tmp_path, monkeypatch)
    resp = asyncio.run(dyva.handle_image_delete(_Req(query={"name": "map.jpg"})))
    assert json.loads(resp.text)["removed"] is True
    assert not (img / "map.jpg").exists()


def test_delete_still_rejects_a_non_image_name(tmp_path, monkeypatch):
    # the extension guard is what stops `name=history.json` wiping the index.
    _store(tmp_path, monkeypatch)
    resp = asyncio.run(dyva.handle_image_delete(_Req(query={"name": "history.json"})))
    assert resp.status == 400
    assert (tmp_path / "images" / "history.json").exists()


# ---- full-res serve --------------------------------------------------------

def test_file_serves_a_webp(tmp_path, monkeypatch):
    _store(tmp_path, monkeypatch)
    resp = asyncio.run(dyva.handle_image_file(_Req(match={"name": "sq.webp"})))
    assert isinstance(resp, web.FileResponse) and not _is404(resp)


def test_file_rejects_a_non_image(tmp_path, monkeypatch):
    _store(tmp_path, monkeypatch)
    resp = asyncio.run(dyva.handle_image_file(_Req(match={"name": "history.json"})))
    assert _is404(resp)


# ---- thumbnail name mapping (the frontend sends `<full file>.webp`) --------

def test_thumb_recovers_the_real_extension(tmp_path, monkeypatch):
    _store(tmp_path, monkeypatch)
    seen = {}

    def _fake_thumb(name):
        seen["name"] = name
        p = os.path.join(dyva.THUMB_DIR, "t.webp")
        with open(p, "wb") as f:
            f.write(b"x")
        return p
    monkeypatch.setattr(dyva, "_make_thumb", _fake_thumb)
    asyncio.run(dyva.handle_image_thumb(_Req(match={"name": "sq.webp.webp"})))
    assert seen["name"] == "sq.webp"            # NOT "sq.webp.png"


def test_thumb_png_still_maps_to_the_png(tmp_path, monkeypatch):
    _store(tmp_path, monkeypatch)
    seen = {}
    monkeypatch.setattr(dyva, "_make_thumb", lambda n: seen.setdefault("name", n) and None)
    asyncio.run(dyva.handle_image_thumb(_Req(match={"name": "gen.png.webp"})))
    assert seen["name"] == "gen.png"


# ---- strict-OpenAI inlining of a local image URL ---------------------------

def test_b64_inliner_handles_a_webp(tmp_path, monkeypatch):
    _store(tmp_path, monkeypatch)
    out = dyva._inline_local_image("sdapi/v1/images/sq.webp")
    assert out is not None and out.startswith("data:image/webp;base64,")


def test_b64_inliner_handles_a_jpg(tmp_path, monkeypatch):
    _store(tmp_path, monkeypatch)
    out = dyva._inline_local_image("https://d/sdapi/v1/images/map.jpg")
    assert out is not None and out.startswith("data:image/jpeg;base64,")


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-v"]))
