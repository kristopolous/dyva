"""Image-edit aliases route like text aliases: the RAW `!name` rides through the
handler (so the worker card and reputation key read `!edit`, not its body), and
the MATCHERS expand it — `uv run pytest tests/test_edit_multipart_alias.py -q`.

History: `_edit_read_request` used to expand the alias itself, on both transports.
That fixed the literal-`!edit`-reached-the-matcher bug, but it threw away the alias
before the worker was registered — so an edit job's card showed the expanded body
(`flux*kontext,...`) while a text job's card showed `!saseo`. Expansion now lives
in the leaf matchers (`edit_key`, `_host_edit_models`, `_edit_plan`), exactly as
the text path expands inside `find_servers`; every caller passes the raw query.

These pin both halves: the read layer keeps the alias, and the matcher resolves it.
Driven directly with stub requests (no network, no DB).
"""
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dyva   # noqa: E402

EDIT_BODY = "flux*kontext,flux*2,boogu,hunyuan*"


class _Part:
    def __init__(self, name, value=None, data=None, filename=None):
        self.name = name
        self._value = value
        self._data = data
        self.filename = filename

    async def text(self):
        return self._value

    async def read(self, decode=False):
        return self._data


class _Reader:
    def __init__(self, parts):
        self._it = iter(parts)

    async def next(self):
        return next(self._it, None)


class _Req:
    """The slice of aiohttp's Request that _edit_read_request touches (multipart)."""
    def __init__(self, parts, ctype="multipart/form-data; boundary=x"):
        self.headers = {"Content-Type": ctype}
        self._parts = parts

    async def multipart(self):
        return _Reader(self._parts)


class _JsonReq:
    """The JSON transport slice of the request."""
    def __init__(self, body):
        self.headers = {"Content-Type": "application/json"}
        self._body = body

    async def json(self):
        return self._body


def test_multipart_edit_keeps_raw_alias(monkeypatch):
    monkeypatch.setattr(dyva, "ALIASES", {"edit": EDIT_BODY})
    parts = [_Part("prompt", value="put them in a wombat costume"),
             _Part("model", value="!edit")]
    prompt, images, model, params = asyncio.run(
        dyva._edit_read_request(_Req(parts)))
    assert prompt == "put them in a wombat costume"
    # The worker card / reputation key must see the alias the user searched with,
    # not its expanded body — expansion happens in the matchers now.
    assert model == "!edit"


def test_json_edit_keeps_raw_alias(monkeypatch):
    monkeypatch.setattr(dyva, "ALIASES", {"edit": EDIT_BODY})
    prompt, images, model, params = asyncio.run(
        dyva._edit_read_request(_JsonReq({"prompt": "hi", "model": "!edit,*"})))
    assert model == "!edit,*"


def test_multipart_no_model_is_none(monkeypatch):
    # A missing/blank model still means "any edit model".
    monkeypatch.setattr(dyva, "ALIASES", {"edit": EDIT_BODY})
    prompt, images, model, params = asyncio.run(
        dyva._edit_read_request(_Req([_Part("prompt", value="hi")])))
    assert model is None


def test_edit_key_resolves_alias(monkeypatch):
    # `!edit` and its body share ONE reputation bucket — the key canonicalises the
    # resolved body, so the alias doesn't get its own stray record.
    monkeypatch.setattr(dyva, "ALIASES", {"edit": EDIT_BODY})
    assert dyva.edit_key("!edit") == dyva.edit_key(EDIT_BODY)
    assert dyva.edit_key("!edit,*") == dyva.edit_key(EDIT_BODY + ",*")


def test_host_edit_models_resolves_alias(monkeypatch):
    # The matcher must expand `!edit` and match the same host as its body — the
    # "no edit model matching '!edit'" failure is guarded here now, not at read time.
    monkeypatch.setattr(dyva, "ALIASES", {"edit": EDIT_BODY})
    monkeypatch.setattr(dyva, "load_servers", lambda: [
        {"server": "h1:8188", "service": "comfyui",
         "models": ["flux1-kontext-dev.safetensors"]}])
    monkeypatch.setattr(dyva, "model_classes", lambda m: {"edit"})
    via_alias = dyva._host_edit_models("h1:8188", "!edit")
    via_body = dyva._host_edit_models("h1:8188", EDIT_BODY)
    assert via_alias and via_alias == via_body


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-v"]))
