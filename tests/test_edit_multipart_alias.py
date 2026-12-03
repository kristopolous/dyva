"""`_edit_read_request` must expand a `!name` routing alias on BOTH transports —
`uv run pytest tests/test_edit_multipart_alias.py -q`.

The bug this pins (seen live on `!edit`): the JSON branch of `_edit_read_request`
runs `expand_aliases` on the `model`, but the multipart branch returned the raw
string. The chat's `edit_image` tool posts multipart (FormData), so `model=!edit`
reached the matcher literally and every host failed "no edit model matching
'!edit'" — while typing the alias BODY (`flux*kontext,...`) worked, because it
needs no expansion. The two are supposed to be identical.

The parser is driven directly with a stub multipart request (no network, no DB).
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
    """The slice of aiohttp's Request that _edit_read_request touches."""
    def __init__(self, parts, ctype="multipart/form-data; boundary=x"):
        self.headers = {"Content-Type": ctype}
        self._parts = parts

    async def multipart(self):
        return _Reader(self._parts)


def test_multipart_edit_expands_alias(monkeypatch):
    monkeypatch.setattr(dyva, "ALIASES", {"edit": EDIT_BODY})
    parts = [_Part("prompt", value="put them in a wombat costume"),
             _Part("model", value="!edit")]
    prompt, images, model, params = asyncio.run(
        dyva._edit_read_request(_Req(parts)))
    assert prompt == "put them in a wombat costume"
    # THE BUG: multipart returned "!edit" raw; it must expand like the JSON branch.
    assert model == EDIT_BODY


def test_multipart_no_model_is_none(monkeypatch):
    # parity with the JSON branch, whose `expand_aliases(...) or None` yields None
    # for a missing/blank model (meaning "any edit model").
    monkeypatch.setattr(dyva, "ALIASES", {"edit": EDIT_BODY})
    prompt, images, model, params = asyncio.run(
        dyva._edit_read_request(_Req([_Part("prompt", value="hi")])))
    assert model is None
