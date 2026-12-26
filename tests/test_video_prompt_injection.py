"""The user's prompt must reach the POSITIVE text node of every reference video
graph — `uv run pytest tests/test_video_prompt_injection.py -q`.

`_submit_video_workflow` prefers a verified reference graph (dyva/workflows/*.json),
patched by `_wf_patch`. That patcher only ever rewrote `PrimitiveStringMultiline.value`,
which the LTX graphs use — but the wan2.1-t2v graph carries its positive prompt inline on
`CLIPTextEncode.text` and the minimax-h3 graph carries it inline on
`MiniMaxH3ReferenceToVideo.prompt`. Neither was touched, so the user's prompt was dropped
and the template's placeholder ("a warm summer breeze blows as a garden of roses sways")
rendered instead — a robot request came back as flowers in a garden.

These lock in that the prompt lands on the positive node for each graph shape, while the
negative prompt and the LTX positive-via-Primitive path are left intact.
"""
import json
import os

import dyva

_P = "a robot jumping over a canyon"


def _patched(fn, prompt=_P):
    with open(os.path.join(dyva._REF_WF_DIR, fn), encoding="utf-8") as f:
        g = json.load(f)
    return dyva._wf_patch(g, prompt, 12345)


def test_wan_t2v_prompt_reaches_positive_not_negative():
    g = _patched("wan2.1-t2v.json")
    assert g["4"]["inputs"]["text"] == _P        # node 4 = KSampler.positive
    assert g["5"]["inputs"]["text"] == ""        # node 5 = negative, left alone


def test_minimax_t2v_prompt_reaches_the_minimax_node():
    g = _patched("minimax-h3-t2v.json")
    assert g["7"]["inputs"]["prompt"] == _P
    assert "garden of roses" not in json.dumps(g)   # the placeholder is gone


def test_no_reference_graph_ships_the_garden_placeholder():
    for fn in ("wan2.1-t2v.json", "minimax-h3-t2v.json"):
        assert "garden of roses" not in json.dumps(_patched(fn)), fn


def test_ltx_t2v_positive_still_patched_negative_untouched():
    # Regression: LTX's positive is a PrimitiveStringMultiline (unchanged path); its
    # negative is an inline CLIPTextEncode that must NOT be overwritten with the prompt.
    g = _patched("ltx-2.3-t2v.json")
    prims = [n for n in g.values()
             if isinstance(n, dict) and n.get("class_type") == "PrimitiveStringMultiline"]
    assert prims and all(n["inputs"]["value"] == _P for n in prims)
    assert g["320:313"]["inputs"]["text"] == \
        "pc game, console game, video game, cartoon, childish, ugly"


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-v"]))
