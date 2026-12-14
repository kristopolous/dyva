# Oversized-Prompt Client-Compaction Nudge

**Status:** BUILT 2026-12-12 (uncommitted; needs a restart to go live), was PARKED
2026-10-19. The old parked discussion is folded in below under "History / open questions
resolved" so the reasoning isn't lost. Code: `COMPACT_NUDGE_TOKENS`, `_compaction_nudge` /
`_pick_compaction_tool` / `_compaction_response` / `_declared_tool_names` in
`dyva/__init__.py`, wired into `_proxy_chat`; setting in the Runaway-context card; tests in
`tests/test_compaction_nudge.py`.

**One-liner:** when a request's prompt crosses a user-set size threshold, dyva asks a
cheap decision model — given only the client's declared `tools` — to call the client's
own compaction tool, and forwards that tool-call back as the response. The client's
harness runs it, self-compacts, and resends a smaller request. dyva executes nothing and
touches no history: it just makes the compaction call the model should have made but
never does.

---

## Why the model won't do it itself (the real motivation)

Some harnesses expose compaction as a model-callable tool (auto-compaction), but the
model almost never calls it on its own — even when it's clearly driving toward the
context wall. Models don't get optimized for opportunistic compaction: nobody runs evals
on hardware capped at ~100k context, or in harnesses that can compact, so there's no
training signal for "you're about to overflow, compact now." The capability is present
and unused. dyva stands in for the missing instinct.

## The symptom this fixes

A client (opencode-style) lets its conversation balloon — e.g. a 536k-token prompt for
`qwen3.8`. Almost nothing in the discovered pool can fit it:
- vllm / llama.cpp reject instantly (`request (N tokens) exceeds the available context
  size`) — fast but useless;
- ollama hosts (the `:11434` majority) can't cleanly reject, so they accept and grind;
- the race churns and gives up with **"no host"** after minutes (seen live: 3-4 min,
  then nothing). The user ate the dead time and got no answer.

## Mechanism (settled)

1. **Trigger — a user setting.** A prompt-token threshold, **`0 = off` by default**,
   living in the **"Runaway context"** settings card in the dashboard
   (`dyva/static/dashboard.html` ~2030, beside "Strip after hosts tried / after search
   time / keep last tool results"). It is just one more number in that section. The user
   owns it because they're the one who knows where their wall is — their hardware, their
   harness. **Proactive on size**: fires when the estimated prompt
   (`_estimate_prompt_tokens`) crosses the threshold, *before* the fruitless search, so
   the dead minutes never happen.
2. **Detection — a decision-model pick, tool-list only.** When a request is
   over-threshold and carries `tools`, dyva sends a tiny probe to a fast decision host:
   **just the tool schemas** plus an engineered prompt — roughly *"If any of these tools
   compacts or reduces the conversation context, call it now. Otherwise do nothing."* The
   probe never sees the oversized context, so it places on any fast host even though the
   real request fits nowhere. Model picks the tool, or abstains. (A model, not a regex:
   "which of these third-party tools reduces context" is fuzzy judgment over a catalogue
   dyva has never seen — the same thing dyva already delegates to decision models.
   Inference is plentiful and beats PCRE at reading intent from an unseen tool catalog.)
3. **Action — forward the tool-call, don't execute.** If the model calls a compaction
   tool, dyva returns that tool-call as the assistant response to the original request,
   well-formed and dialect-correct (`finish_reason: tool_calls`, right shape for the
   request's OpenAI / Ollama / Anthropic dialect). The client's harness runs the tool,
   self-compacts, and resends a smaller request on its own. dyva does nothing further.
4. **Fallback — chain into the strip lever.** If the model abstains or picks an unsafe tool
   (and the request had tools at all), dyva does NOT just race the oversized prompt: it falls
   back to its own lever and strips older tool OUTPUT from the payload in place *now* (honoring
   the `STRIP_ENABLED` master switch), then races the lighter prompt. This is the escalation
   seen needed in the wild — opencode triggered the nudge but declares no model-callable
   compaction tool, so without the fallback it just ground the 366k prompt. If there's nothing
   to strip (no tool outputs, or STRIP_ENABLED off) it races normally. The request declaring no
   tools at all → no nudge, by construction.

## Footgun — resolved to the constrained-selector stance

The parked risk: a model told "pick a tool to reduce context" could pick something
destructive (`bash rm`, `delete_files`) and the client would execute it. Chosen stance
(was stance 1 of 3): **constrained selector + abstain.** The probe prompt is engineered
to call ONLY a tool that plainly compacts/reduces the conversation, and to return nothing
when unsure; an abstain falls through to the honest overflow path. Two things shrink the
blast radius further now that the design is concrete:
- dyva only ever emits a tool the **client itself declared** — so whatever it forwards is
  something the user's own harness already authorized and knows how to run.
- the user **opted in** by setting the threshold above 0; off by default.

## Where it sits among the existing levers

- **This nudge** = client-side, earlier, proactive on prompt size: hand the client's own
  compaction tool-call back so the client shrinks itself.
- **Strip-tool-output clamp** (already built, `STRIP_*`, `_strip_tool_output`,
  `brainstorm/strip-tool-output-on-search-failure.md`) = dyva-side, last-ditch, tripped by
  search *failure* (100 hosts / 1200s). Stays as-is. It only helps when the bloat is in
  tool *outputs*; a 536k conversation of pasted content is untouched by it — which is part
  of why this nudge is wanted.
- **Honest overflow error** (the parked note's "simpler adjacent lever"): surface the real
  `exceeds the available context size` once nothing can fit, so a client's native
  compact-and-retry fires. Still worth doing independently; it's the natural fallback when
  the nudge abstains. (Respect the standing rule: no stopwatch/host cap bolted onto the
  race — "can't fit" is decided by candidate/ctx-limit knowledge, not a timer.)

## Build sketch (not a task list — the shape)

- **Setting:** one number in the Runaway-context card (`setCompactNudgeTokens`-style id,
  `0 = off`), wired through the same settings save/load path as the `setStrip*` knobs; a
  matching module-level default (beside `STRIP_*`) and inclusion in the settings schema.
- **Trigger point:** in the chat-completions / messages handler, after `_estimate_prompt_tokens`
  / `_stash_want_ctx` and before the race commits — if over threshold and `tools` present,
  run the probe.
- **Probe:** reuse the decision-model path (the `/v1/systemone`-style small-model call) with
  a payload of just the tool schemas + the compaction prompt; parse a tool-call out of the
  reply (or abstain).
- **Emit:** build a `finish_reason: tool_calls` response carrying the picked tool-call,
  rendered in the request's dialect (reuse the existing chat-shape / to_openai / to_anthropic
  converters). Account/short-circuit so the worker view reads as a resolved turn, not a
  fruitless search.
- **No JS test harness** for the dashboard knob (pytest covers `dyva/__init__.py` only); the
  server-side trigger/probe/emit is TDD-able with fake sessions like the other race tests.

---

## History / open questions resolved

The 2026-10-19 parked version left these open; the 2026-12-12 conversation settled them:
- **Trigger** — was "big ctx + ~10 min search + a manual user flag." Now: a single
  **user-set size threshold**, proactive, no flag, no timer. The user sets their own wall.
- **Execute vs nudge** — confirmed **nudge only**: dyva emits the client's tool-call and the
  client executes. dyva never runs anything and never edits history. (dyva summarizing the
  context itself stays out of scope; the strip clamp is the only dyva-side edit, and it's a
  separate lever.)
- **Selection** — confirmed **decision-model pick**, fed **only the tool list** (no context
  window needed), abstain when there's no compaction tool.
- **Footgun** — resolved to constrained-selector + abstain, bounded to client-declared tools.
- **Load-bearing assumption still true:** the nudge only nets a win if the client exposes a
  model-callable compaction tool. Many harnesses do (auto-compaction); where one doesn't, the
  model abstains and we fall back to the honest overflow error. Worth a quick confirm of which
  real clients (opencode et al.) declare such a tool before leaning on it in the wild.
