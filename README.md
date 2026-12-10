<p align="center">
  <img width="832" height="480" alt="2026-10-09-03h11m20s_seed93365271_fix the characters hat and make sure it says dyva clean up the compression artifacts and make the" src="https://github.com/user-attachments/assets/541d3805-67e3-4aeb-86ba-9d48d493d540" />
<br/>
  <a href=https://pypi.org/project/dyva><img src=https://badge.fury.io/py/dyva.svg/></a>
  <a href=https://pepy.tech/projects/dyva><img src=https://static.pepy.tech/badge/dyva/week></a><br/> 
 <br/><b>Try it now</b><br/>
  <code>uvx dyva</code><br/>
</p>

---

## Dyva is Free Tokens
### There's a [demo server](https://9ol.es/11434). You can connect it to hermes, pi, whatever you want. No API key, signup, or  install needed.

Just do this:
```
Base URL: https://9ol.es/11434
Model: qwen3.8
```

(Don't make me pull it...)

#### Read on. The docs are human written.

https://github.com/user-attachments/assets/9417c9fc-2e13-4844-9b17-5fc4cdbefcee


[Join the Discord for feature announcements](https://discord.gg/tw3Fsq4mqb)

**Dyva** is a dynamic proxy that routes to open AI tech such as LLM servers, found on security search engines.¹

They are all continually tested through reference installations of the current and historical versions.

Dyva is capable of text generation, embeddings, systemone (JEV) decision models, vision, tool calling, image generation and editing, video generation, TTS, and music generation in a unified interface with state of the art, real-time tunable router providing sub 1s latency. 

It's ollama, OpenAI, and Anthropic compatible so you can use it in coding harnesses, desktop agents like hermes, or even minimal tools, like [llcat](https://github.com/day50-dev/llcat).

Dyva supports unified workflows for stable diffusion, MiniMax H3, Z-image, LTX 2.2, 2.3, 2.5, Qwen-Image, loras, iris, Flux.1, 2 and 3, including the Klein variations, and much more. You can just chat with the agent and have it do it for you.

[Use the demo server](https://9ol.es/11434) or run it yourself with a few keystrokes on Linux, Windows, Mac, and even Android. 

```
uvx dyva
```

**No uv?** If you have `git` and Python 3.10+, one line clones it, builds a virtualenv, installs the deps, and starts it up:

```
curl -fsSL https://9ol.es/dyvash | bash
```

It installs to `~/dyva`; start it again anytime with `~/dyva/start.sh` (any dyva flags pass straight through). macOS note: the built-in `python3` is 3.9, which is too old install a newer one first with `brew install python`, pyenv, or from [python.org](https://www.python.org/downloads/).

Along with being so ollama-compatible the ollama client doesn't know the difference, dyva has a feature-rich front-end with chat that includes image generation, web search, sub-agents, documents, host drilldown and exploration, video generation, tts, stats, geomaps, and even graphically tweaking the routing algorithm.

Memory footprint is under 300MB. The demo server which often serves over 1B tokens a day without any issue, is a 2015 era desktop. Dyva runs just about anywhere.

It has both light and dark mode. Out of whim and mischief you toggle it by clicking on the D in the logo. what do the letters do? Find out!
<div align="center">
  <img width="45%" alt="sshot" src="https://github.com/user-attachments/assets/7e02db46-bf57-43fd-bacb-21c83c14d3ae" />
  <img width="45%" alt="sshot" src="https://github.com/user-attachments/assets/5126f11a-5d08-4136-95cc-2cbfa37f49fa" />
</div>

## Querying for models
<a href="https://github.com/user-attachments/assets/d3cd9d65-b373-494d-a58d-25ed3de848bb">
  <img  align="left"  src="https://github.com/user-attachments/assets/d3cd9d65-b373-494d-a58d-25ed3de848bb"  alt="Thumbnail" width="25%">
</a>
The varieties of models and heterogeneity of installations are unified through a model query syntax which allows any tool to leverage any subslice of the pool by specifying the query *as* the model to use. 

This is designed so you can slice and dice the pool in any application.

For instance `*` means use any model. `>2026` means anything released after 2026, `qwen>2026>10gb,gemma4` means 'use any qwen released in 2026 over 10gb and fallback to Gemma4 if you can't find any"

The details:

* Specified as partial strings or globs such as `qwen*27b` or even `abliterated` for the times you want to slip into something more comfortable.
* As fallbacks with a comma such as `gemma3,qwen3.6` (try the first, fall back to the second)
* As a pool with a pipe such as `gemma3|qwen3.6` (match either, pooled into one candidate set and ranked by the usual reputation/priority — unlike the comma, neither goes first). `|` binds tighter than `,`, so `a|b,c` pools a and b, then falls back to c. A `;`facet or size/date predicate binds tighter still — to the single pipe alternative it's written on, not the whole pool (`qwen4|qwen3*flash;tps>100` filters only the flash side) — so the full precedence, loosest to tightest, is `,` → `|` → `;` → size/date ops → globs.
* By size like `qwen >10gb` (or the consistent block form `qwen;size>10gb`)
* By release date like `qwen>2026` (or `qwen;date>2026`).

They can be stacked so `qwen>2026>5gb` means the newer large qwens — the same as `qwen;date>2026;size>5gb`. [You can also slice by many other fields](https://github.com/kristopolous/dyva/tree/main/dyva#model-names-are-routing-patterns).

## Finding new hosts
You can multi-source host lists or bring your own. There's a separate survey tool called [graflex](graflex).

That means [dyva](dyva) can sit on top of your own infrastructure as well as strangers from the Internet.


There's also a [simple command line](docs/freeollama.md).


#### Notes

**Is this dangerous?**

Not really. The pool is truly international and dyva only uses idle machines listed in public search engines. It's arguably below the level of Napster, torrents and Tor. 

**Does this expose me?**

Not really. Other dyva servers get flagged and excluded from the survey so this will not just become a hall of mirrors. You can avoid getting picked up by other scanners in the wild by adding a `base_path`, this is configurable in settings on the dash. 

**What about honeypots?**

Yes! This one is real. Running dyva *might* get you blocked temporarily (~4 days) from numerous sites on CDNs such as Cloudflare. This includes IoT networks, imdb, huggingface, cloud storage, all kinds of stuff... even banks. The public surveys have honeypots with tripwires that get the `srcaddr` (you) put in some temporary ban pool with an expiry merely by a `tcp_connect()`. These are also called canaries in the literature.

However, there's a rich testing and probing harness in dyva to block these machines based on an ensemble of techniques. Canary tripping is effectively solved and I haven't seen it in months. But of course, absence of evidence doesn't mean much.

You can also sweep and mark based on model queries to quarantine them but it's a slightly moving target because a static list of honeypots defeats the purpose. There is a protocol called [gossiper](docs/gossiper.md) that's intended to mostly mitigate this. YMMV. Also see the [survey](docs/survey.md) for more notes.

You can also disable all the public surveys in the dash and just use your own list of hosts if you want this to be an enterprise SAAS product. Go put on a tie I guess...

<img alt="dyva-ender" src="https://github.com/user-attachments/assets/2c3c10fa-76f2-4f68-9c3d-2c3c855ef461" />

[ 1 ] [Ollama](https://ollama.com/), [vLLM](https://github.com/vllm-project/vllm), [LM Studio](https://lmstudio.ai/), [LocalAI](https://localai.io/), [SGLang](https://github.com/sgl-project/sglang), [KTransformers](https://github.com/kvcache-ai/ktransformers), [Axon](https://github.com/HaseebKhalid1507/axon), [ExLlamaV3](https://github.com/turboderp-org/exllamav3), [oMLX](https://github.com/jundot/omlx), [MLX](https://github.com/ml-explore/mlx), [llama.cpp](https://github.com/ggml-org/llama.cpp), [ds4 (DwarfStar)](https://github.com/antirez/ds4), [Colibrì](https://github.com/JustVugg/colibri), [Strata](https://github.com/Niko1221/Strata), [Fooocus](https://github.com/lllyasviel/Fooocus), [ComfyUI](https://comfy.org), [A1111 (stable-diffusion-webui)](https://github.com/AUTOMATIC1111/stable-diffusion-webui), [FishAudio](https://github.com/fishaudio), [Chatterbox](https://github.com/resemble-ai/chatterbox), and [Gradio](https://gradio.app/) hosts from [Shodan](https://www.shodan.io/), [ZoomEye](https://www.zoomeye.org/), [Censys](https://search.censys.io/), [Hunter.how](https://hunter.how/) and [FOFA](https://fofa.info/) with graceful failover, context-window scaling and compression, and honeypot detection. 
