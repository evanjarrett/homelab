# Open WebUI image generation (ComfyUI)

Open WebUI keeps these settings in its DB, not in env, so they live here as files plus
`apply.py`, which writes them. This folder is in `.sourceignore`: Flux doesn't apply it.

Applied 2026-12-08 (backup: `data/webui.db.bak-20261208-before-imagegen` on the PVC).

- Connections, both ComfyUI at `http://comfyui.llm.svc.cluster.local:8188` (../../llm/50-comfyui.yaml):
  - **FLUX 3 Klein** (`flux3-klein`): default for generation and editing.
    - `flux3_t2i.json`: 16 steps, cfg 1, euler/simple, ModelSamplingFlux shift log(16), no upsampler.
    - `flux3_edit.json`: the chat image goes in as a reference latent (ReferenceMultiLatent), and the output is sized to the input at ~1 MP.
  - **Z-Image Turbo** (`z-image-turbo`): generation only (`zimage_t2i.json`): 8 steps, cfg 1, res_multistep, AuraFlow shift 3.
  - **Ming Design (transparent)** (`ming-transparent`, added 2026-12-22): generation only (`ming_transparent_t2i.json`), 12 steps, cfg 1. Real RGBA output; the trigger phrase is prepended in the workflow. ~18 s warm, ~31 s cold at 1024x1024, ~15.4 GB VRAM. MIT.
- Prompt writing: `image_generation.prompt.enable` on. The task model (`qwen` -> Radiance) turns the chat into an image prompt with `image_prompt_template.txt`, which is BFL's FLUX 3 upsampler system prompt adapted to Open WebUI's template (chat history in, `{"prompt": ...}` out). Tested 2026-12-08: ~5 s on Radiance and quality on par with BFL's own upsampler, versus ~9 s for that upsampler on the RTX 2000.

Changing a workflow: edit the file, rerun `apply.py` (see its docstring), restart Open WebUI. Node ids
must keep matching the node mappings in `apply.py`.

## qwen system prompt (`model_overrides.py`)

With Open WebUI's ~40 native builtin tools offered, qwen often answered "make an image of..." with
an invented description and never called `generate_image`: 3 tool calls in 10 test turns. A
one-paragraph system prompt on a `qwen` model override fixed it: 10 of 10. `model_overrides.py`
writes that override (applied 2026-12-08, backup `data/webui.db.bak-20261208-142747-models`). It
is also visible and editable in Admin > Models > qwen.

2026-12-22: qwen sometimes refused ("the image generation service is currently unavailable") without
calling the tool, and then repeated its own refusal for the rest of the chat. The prompt now covers
that (numbers in `model_overrides.py`). If it still happens, start a new chat or regenerate the
refused reply. FLUX 3 Klein outputs RGB only: asking for a transparent background gives a painted
checkerboard, not alpha. Pick the Ming Design (transparent) image model for that.
