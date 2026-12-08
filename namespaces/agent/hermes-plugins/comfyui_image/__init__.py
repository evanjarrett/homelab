"""image_generate backend: the in-cluster ComfyUI (namespaces/llm/50-comfyui.yaml).

Submits a fixed API-format workflow to ``POST /prompt``, polls ``/history/<id>``, downloads the
output through ``/view`` and caches it under ``$HERMES_HOME/cache/generated/images/`` (the API
server inlines that file into the reply, so Open WebUI shows it).

Models (``image_gen.comfyui.model``):
  flux3-klein    FLUX 3 Image Klein int8, 16 steps. Text-to-image and edits (source image +
                 up to 2 references through ReferenceMultiLatent). Default. FLUX Kommunity
                 License: commercial use of outputs OK under US$5M revenue, outputs reviewed.
  z-image-turbo  Z-Image-Turbo int8, 8 steps. Text-to-image only (edits fall back to FLUX 3).

Config (all optional): image_gen.comfyui.url (default the llm-namespace Service),
image_gen.comfyui.model, image_gen.comfyui.timeout (seconds, default 600: a cold start loads
~10 GB of weights before the first step).
"""

from __future__ import annotations

import base64
import logging
import random
import time
import uuid
from typing import Any, Optional

from agent.image_gen_provider import (
    DEFAULT_ASPECT_RATIO, ImageGenProvider, error_response, resolve_aspect_ratio, save_b64_image,
    success_response)

logger = logging.getLogger(__name__)

PROVIDER = "comfyui"
DEFAULT_URL = "http://comfyui.llm.svc.cluster.local:8188"
DEFAULT_MODEL = "flux3-klein"
DEFAULT_TIMEOUT = 600
MAX_REFERENCES = 2  # besides the primary source image

# ~1 MP, multiples of 16 (both models are trained around 1 MP).
SIZES = {"landscape": (1344, 768), "square": (1024, 1024), "portrait": (768, 1344)}

MODELS: dict[str, dict[str, Any]] = {
    "flux3-klein": {
        "display": "FLUX 3 Image Klein",
        "speed": "~13s warm, ~50s cold",
        "strengths": "Prompt adherence, text in images, edits",
        "price": "local",
    },
    "z-image-turbo": {
        "display": "Z-Image Turbo",
        "speed": "~10s warm",
        "strengths": "Fast photoreal, text-to-image only",
        "price": "local",
    },
}

_LOG16 = 2.772588722239781  # ln(16): FLUX 3 Klein's fixed ModelSamplingFlux shift


def _flux3_base(prompt: str, width: int, height: int, seed: int) -> dict[str, Any]:
    return {
        "1": {"class_type": "UNETLoader",
              "inputs": {"unet_name": "flux3-image-klein-int8-convrot.safetensors", "weight_dtype": "default"}},
        "2": {"class_type": "CLIPLoader",
              "inputs": {"clip_name": "qwen3vl_4b_int8_convrot.safetensors", "type": "flux3", "device": "default"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": "flux2-vae.safetensors"}},
        "4": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["2", 0], "text": prompt}},
        "5": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["2", 0], "text": ""}},
        "6": {"class_type": "EmptyFlux2LatentImage", "inputs": {"width": width, "height": height, "batch_size": 1}},
        "7": {"class_type": "ModelSamplingFlux",
              "inputs": {"model": ["1", 0], "max_shift": _LOG16, "base_shift": _LOG16,
                         "width": width, "height": height}},
        "8": {"class_type": "KSampler",
              "inputs": {"model": ["7", 0], "positive": ["4", 0], "negative": ["5", 0],
                         "latent_image": ["6", 0], "seed": seed, "steps": 16, "cfg": 1.0,
                         "sampler_name": "euler", "scheduler": "simple", "denoise": 1.0}},
        "9": {"class_type": "VAEDecode", "inputs": {"samples": ["8", 0], "vae": ["3", 0]}},
        "10": {"class_type": "SaveImage", "inputs": {"images": ["9", 0], "filename_prefix": "hermes-flux3"}},
    }


def _flux3_edit(prompt: str, seed: int, images: list[str]) -> dict[str, Any]:
    """Output size follows the primary image (scaled to ~1 MP); every image is a reference."""
    wf = _flux3_base(prompt, 1024, 1024, seed)
    wf["10"]["inputs"]["filename_prefix"] = "hermes-flux3-edit"
    refs: dict[str, Any] = {}
    for i, name in enumerate(images):
        node = str(20 + i)
        wf[node] = {"class_type": "LoadImage", "inputs": {"image": name}}
        refs[f"images.image{i}"] = [node, 0]
    wf["12"] = {"class_type": "ImageScaleToTotalPixels",
                "inputs": {"image": ["20", 0], "upscale_method": "lanczos", "megapixels": 1.0,
                           "resolution_steps": 16}}
    wf["13"] = {"class_type": "GetImageSize", "inputs": {"image": ["12", 0]}}
    wf["6"]["inputs"].update(width=["13", 0], height=["13", 1])
    wf["14"] = {"class_type": "ReferenceMultiLatent",
                "inputs": {"positive": ["4", 0], "negative": ["5", 0], "vae": ["3", 0],
                           "resolution": "resize", "resolution.megapixels": 1.0, **refs}}
    wf["8"]["inputs"].update(positive=["14", 0], negative=["14", 1])
    return wf


def _zimage(prompt: str, width: int, height: int, seed: int) -> dict[str, Any]:
    return {
        "1": {"class_type": "UNETLoader",
              "inputs": {"unet_name": "z_image_turbo_int8_convrot.safetensors", "weight_dtype": "default"}},
        "2": {"class_type": "CLIPLoader",
              "inputs": {"clip_name": "qwen_3_4b_fp8_mixed.safetensors", "type": "lumina2", "device": "default"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": "zimage_ae.safetensors"}},
        "4": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["2", 0], "text": prompt}},
        "5": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["2", 0], "text": ""}},
        "6": {"class_type": "EmptySD3LatentImage", "inputs": {"width": width, "height": height, "batch_size": 1}},
        "7": {"class_type": "ModelSamplingAuraFlow", "inputs": {"model": ["1", 0], "shift": 3.0}},
        "8": {"class_type": "KSampler",
              "inputs": {"model": ["7", 0], "positive": ["4", 0], "negative": ["5", 0],
                         "latent_image": ["6", 0], "seed": seed, "steps": 8, "cfg": 1.0,
                         "sampler_name": "res_multistep", "scheduler": "simple", "denoise": 1.0}},
        "9": {"class_type": "VAEDecode", "inputs": {"samples": ["8", 0], "vae": ["3", 0]}},
        "10": {"class_type": "SaveImage", "inputs": {"images": ["9", 0], "filename_prefix": "hermes-zimage"}},
    }


def _config() -> dict[str, Any]:
    try:
        from hermes_cli.config import load_config

        section = (load_config() or {}).get("image_gen") or {}
        sub = section.get(PROVIDER) if isinstance(section, dict) else None
        return sub if isinstance(sub, dict) else {}
    except Exception as exc:  # config unreadable: run on defaults
        logger.debug("comfyui: could not load image_gen.comfyui config: %s", exc)
        return {}


def _read_source(src: str) -> tuple[bytes, str]:
    """Bytes + extension of a source image (data:, http(s), or a local path) via Hermes's resolver,
    which applies its own SSRF / path-allowlist / size checks."""
    from tools.context import run_async
    from tools.image_source import ResolveContext, resolve_image_source

    resolved = run_async(resolve_image_source(src, ResolveContext()))
    ext = {"image/jpeg": "jpg", "image/webp": "webp", "image/gif": "gif"}.get(resolved.mime or "", "png")
    return resolved.data, ext


class ComfyUIImageGenProvider(ImageGenProvider):
    @property
    def name(self) -> str:
        return PROVIDER

    @property
    def display_name(self) -> str:
        return "ComfyUI (in-cluster)"

    def is_available(self) -> bool:
        return True  # no credentials; reachability is reported per call

    def list_models(self) -> list[dict[str, Any]]:
        return [{"id": k, **v} for k, v in MODELS.items()]

    def default_model(self) -> Optional[str]:
        return DEFAULT_MODEL

    def get_setup_schema(self) -> dict[str, Any]:
        return {"name": "ComfyUI (in-cluster)", "badge": "local", "tag": "FLUX 3 Klein / Z-Image on the RTX 2000",
                "env_vars": []}

    def capabilities(self) -> dict[str, Any]:
        return {"modalities": ["text", "image"], "max_reference_images": MAX_REFERENCES}

    def generate(
        self,
        prompt: str,
        aspect_ratio: str = DEFAULT_ASPECT_RATIO,
        *,
        image_url: Optional[str] = None,
        reference_image_urls: Optional[list[str]] = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        import requests

        prompt = (prompt or "").strip()
        aspect = resolve_aspect_ratio(aspect_ratio)
        cfg = _config()
        model = cfg.get("model") if cfg.get("model") in MODELS else DEFAULT_MODEL
        base = str(cfg.get("url") or DEFAULT_URL).rstrip("/")
        timeout = float(cfg.get("timeout") or DEFAULT_TIMEOUT)

        def fail(error: str, error_type: str = "provider_error") -> dict[str, Any]:
            return error_response(error=error, error_type=error_type, provider=PROVIDER, model=model,
                                  prompt=prompt, aspect_ratio=aspect)

        if not prompt:
            return fail("Prompt is required and must be a non-empty string", "invalid_argument")

        sources = [s.strip() for s in [image_url, *(reference_image_urls or [])] if isinstance(s, str) and s.strip()]
        sources = sources[: 1 + MAX_REFERENCES]
        seed = random.randint(0, 2**53 - 1)
        modality = "image" if sources else "text"

        try:
            if sources:
                model = "flux3-klein"  # the only edit-capable workflow
                names = []
                for i, src in enumerate(sources):
                    data, ext = _read_source(src)
                    up = requests.post(
                        f"{base}/upload/image",
                        files={"image": (f"hermes-src-{uuid.uuid4().hex[:12]}-{i}.{ext}", data)},
                        data={"overwrite": "true"}, timeout=60)
                    up.raise_for_status()
                    info = up.json()
                    names.append(f"{info['subfolder']}/{info['name']}" if info.get("subfolder") else info["name"])
                workflow = _flux3_edit(prompt, seed, names)
            else:
                w, h = SIZES[aspect]
                workflow = (_zimage if model == "z-image-turbo" else _flux3_base)(prompt, w, h, seed)

            resp = requests.post(f"{base}/prompt", json={"prompt": workflow, "client_id": f"hermes-{uuid.uuid4().hex}"},
                                 timeout=30)
            if resp.status_code >= 400:
                return fail(f"ComfyUI rejected the workflow ({resp.status_code}): {resp.text[:500]}", "api_error")
            prompt_id = resp.json()["prompt_id"]

            deadline = time.monotonic() + timeout
            entry = None
            while time.monotonic() < deadline:
                hist = requests.get(f"{base}/history/{prompt_id}", timeout=30).json()
                entry = hist.get(prompt_id)
                if entry and (entry.get("status") or {}).get("completed") is not None:
                    break
                time.sleep(1.0)
            else:
                return fail(f"ComfyUI did not finish within {int(timeout)}s (prompt {prompt_id})", "timeout")

            status = (entry or {}).get("status") or {}
            if status.get("status_str") == "error":
                msgs = [m for m in status.get("messages") or [] if m and m[0] == "execution_error"]
                detail = msgs[0][1].get("exception_message", "") if msgs else ""
                return fail(f"ComfyUI execution failed: {detail}".strip(), "api_error")
            images = [img for out in (entry.get("outputs") or {}).values() for img in out.get("images") or []]
            if not images:
                return fail("ComfyUI finished without an output image", "empty_response")
            img = images[0]
            view = requests.get(f"{base}/view", params={"filename": img["filename"], "subfolder": img.get("subfolder", ""),
                                                         "type": img.get("type", "output")}, timeout=60)
            view.raise_for_status()
            path = save_b64_image(base64.b64encode(view.content).decode("ascii"), prefix=f"comfyui_{model}")
        except requests.RequestException as exc:
            return fail(f"ComfyUI request failed ({base}): {exc}", "connection_error")
        except Exception as exc:
            logger.debug("comfyui image generation failed", exc_info=True)
            return fail(f"ComfyUI image generation failed: {exc}")

        size = "source-sized" if sources else "x".join(map(str, SIZES[aspect]))
        return success_response(image=str(path), model=model, prompt=prompt, aspect_ratio=aspect, provider=PROVIDER,
                                modality=modality, extra={"seed": seed, "size": size, "display": MODELS[model]["display"]})


def register(ctx) -> None:
    ctx.register_image_gen_provider(ComfyUIImageGenProvider())
