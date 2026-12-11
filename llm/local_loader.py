"""Local-only LLM discovery and execution with automatic VRAM cleanup (LLM-01).

Strictly local — zero cloud API calls, zero API keys required.
Supports:
  - HuggingFace local folders via `transformers` (built into most ComfyUI installs)
  - Quantized `.gguf` files via optional `llama-cpp-python` (CPU or GPU offload)
  - Automatic VRAM cleanup (`unload_after_run=True`) to protect GPU memory for
    heavy downstream video/image models such as MiniMax H3.
"""

from __future__ import annotations

import gc
import inspect
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

try:
    from ..core.clip_registry import comfy_background_context
    from ..core.image_utils import pil_to_comfy_tensor, resize_for_slot
except ImportError:
    from core.clip_registry import comfy_background_context
    from core.image_utils import pil_to_comfy_tensor, resize_for_slot

_THINK_TAG_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)

NO_LOCAL_MODEL_SENTINEL = "(none — use bypass_template)"


def _default_model_search_dirs(repo_root: Optional[Path] = None) -> List[Path]:
    dirs: List[Path] = []
    try:
        import folder_paths  # type: ignore

        models_dir = Path(folder_paths.models_dir)
        for sub in ("LLM", "llm", "text_encoders", "checkpoints_llm"):
            cand = models_dir / sub
            if cand.is_dir():
                dirs.append(cand.resolve())
    except Exception:
        pass

    if repo_root is not None:
        local_dir = (Path(repo_root) / "models" / "LLM").resolve()
        if local_dir.is_dir():
            dirs.append(local_dir)

    # Deduplicate preserving order
    unique: List[Path] = []
    seen = set()
    for d in dirs:
        if d not in seen:
            seen.add(d)
            unique.append(d)
    return unique


def discover_local_models(
    extra_dirs: Optional[Sequence[str | Path]] = None,
    repo_root: Optional[Path] = None,
) -> Dict[str, Path]:
    """Discover local HuggingFace LLM directories and .gguf files.

    Returns mapping of display label -> absolute Path.
    """
    search_dirs = _default_model_search_dirs(repo_root=repo_root)
    if extra_dirs:
        for d in extra_dirs:
            p = Path(d).resolve()
            if p.is_dir() and p not in search_dirs:
                search_dirs.append(p)

    found: Dict[str, Path] = {}
    for base in search_dirs:
        # GGUF files (up to 2 levels deep)
        for gguf in sorted(base.glob("*.gguf")) + sorted(base.glob("*/*.gguf")):
            label = f"[GGUF] {gguf.relative_to(base).as_posix()}"
            found.setdefault(label, gguf.resolve())

        # HuggingFace local folders containing config.json
        for cfg in sorted(base.glob("*/config.json")):
            model_dir = cfg.parent.resolve()
            label = f"[HF] {model_dir.name}"
            found.setdefault(label, model_dir)

    return found


def resolve_local_model_path(
    model_choice: str,
    extra_dirs: Optional[Sequence[str | Path]] = None,
    repo_root: Optional[Path] = None,
) -> Path:
    """Resolve a dropdown label or explicit filesystem path to an existing local LLM."""
    if not model_choice or model_choice == NO_LOCAL_MODEL_SENTINEL:
        raise FileNotFoundError(
            "No local LLM model selected. Place a HuggingFace LLM folder or .gguf file in "
            "ComfyUI/models/LLM/ or switch engine to 'bypass_template'."
        )

    direct = Path(model_choice)
    if direct.exists():
        return direct.resolve()

    catalog = discover_local_models(extra_dirs=extra_dirs, repo_root=repo_root)
    if model_choice in catalog:
        return catalog[model_choice]

    raise FileNotFoundError(
        f"Local model '{model_choice}' not found. Checked ComfyUI/models/LLM/ and local paths."
    )


def _cleanup_vram() -> None:
    gc.collect()
    try:
        import torch  # type: ignore

        if torch.cuda.is_available():
            torch.cuda.empty_cache()
            torch.cuda.ipc_collect()
    except Exception:
        pass
    try:
        import comfy.model_management as mm  # type: ignore

        mm.soft_empty_cache()
    except Exception:
        pass


# Lightweight in-process cache when user sets unload_after_run=False
_LOADED_CACHE: Dict[Tuple[str, str, str], object] = {}


def generate_local_transformers(
    model_path: str | Path,
    system_prompt: str,
    user_prompt: str,
    device: str = "auto",
    quantization: str = "auto",
    temperature: float = 0.4,
    max_new_tokens: int = 768,
    unload_after_run: bool = True,
) -> str:
    """Run strictly local causal LM inference using HuggingFace transformers."""
    try:
        import torch  # type: ignore
        from transformers import AutoModelForCausalLM, AutoTokenizer  # type: ignore
    except ImportError as exc:
        raise RuntimeError(
            "The 'transformers' and 'torch' packages are required for 'transformers_local'. "
            "Use 'bypass_template' or install transformers."
        ) from exc

    mpath = Path(model_path).resolve()
    if not mpath.is_dir():
        raise FileNotFoundError(f"HuggingFace local model directory not found: {mpath}")

    cache_key = ("hf", str(mpath), f"{device}:{quantization}")
    cached = None if unload_after_run else _LOADED_CACHE.get(cache_key)

    if cached is not None:
        tokenizer, model = cached  # type: ignore
    else:
        tokenizer = AutoTokenizer.from_pretrained(str(mpath), local_files_only=True)

        use_cuda = (device == "cuda") or (device == "auto" and torch.cuda.is_available())
        load_kwargs: Dict[str, object] = {"local_files_only": True}

        if quantization == "4bit" and use_cuda:
            load_kwargs["load_in_4bit"] = True
            load_kwargs["device_map"] = "auto"
        else:
            if quantization == "bf16" or (quantization == "auto" and use_cuda and torch.cuda.is_bf16_supported()):
                load_kwargs["torch_dtype"] = torch.bfloat16
            elif quantization == "fp16" or (quantization == "auto" and use_cuda):
                load_kwargs["torch_dtype"] = torch.float16
            else:
                load_kwargs["torch_dtype"] = torch.float32

            if use_cuda:
                load_kwargs["device_map"] = "auto"

        model = AutoModelForCausalLM.from_pretrained(str(mpath), **load_kwargs)
        if not use_cuda:
            model = model.to("cpu")
        model.eval()
        if not unload_after_run:
            _LOADED_CACHE[cache_key] = (tokenizer, model)

    try:
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]
        if hasattr(tokenizer, "apply_chat_template") and getattr(tokenizer, "chat_template", None):
            try:
                formatted = tokenizer.apply_chat_template(
                    messages,
                    tokenize=False,
                    add_generation_prompt=True,
                    enable_thinking=False,
                )
            except TypeError:
                formatted = tokenizer.apply_chat_template(
                    messages,
                    tokenize=False,
                    add_generation_prompt=True,
                )
        else:
            formatted = f"System:\n{system_prompt}\n\nUser:\n{user_prompt}\n\nAssistant:\n"

        inputs = tokenizer(formatted, return_tensors="pt")
        target_dev = next(model.parameters()).device
        inputs = {k: v.to(target_dev) for k, v in inputs.items()}
        input_len = inputs["input_ids"].shape[1]

        do_sample = temperature > 0.01
        gen_kwargs: Dict[str, object] = {
            "max_new_tokens": max(64, int(max_new_tokens)),
            "do_sample": do_sample,
            "pad_token_id": tokenizer.eos_token_id,
        }
        if do_sample:
            gen_kwargs["temperature"] = float(temperature)
            gen_kwargs["top_p"] = 0.9

        with torch.no_grad():
            output_ids = model.generate(**inputs, **gen_kwargs)

        new_tokens = output_ids[0][input_len:]
        return tokenizer.decode(new_tokens, skip_special_tokens=True).strip()
    finally:
        if unload_after_run:
            _LOADED_CACHE.pop(cache_key, None)
            try:
                del model
                del tokenizer
            except Exception:
                pass
            _cleanup_vram()


def generate_local_gguf(
    model_path: str | Path,
    system_prompt: str,
    user_prompt: str,
    device: str = "auto",
    temperature: float = 0.4,
    max_new_tokens: int = 768,
    unload_after_run: bool = True,
) -> str:
    """Run strictly local GGUF inference using llama-cpp-python."""
    try:
        from llama_cpp import Llama  # type: ignore
    except ImportError as exc:
        raise RuntimeError(
            "Optional package 'llama-cpp-python' is not installed. "
            "Install llama-cpp-python to run .gguf models locally, or use 'transformers_local' / 'bypass_template'."
        ) from exc

    mpath = Path(model_path).resolve()
    if not mpath.is_file():
        raise FileNotFoundError(f"Local GGUF model file not found: {mpath}")

    n_gpu_layers = 0 if device == "cpu" else -1
    cache_key = ("gguf", str(mpath), f"{n_gpu_layers}")
    llm = None if unload_after_run else _LOADED_CACHE.get(cache_key)

    if llm is None:
        llm = Llama(
            model_path=str(mpath),
            n_ctx=4096,
            n_gpu_layers=n_gpu_layers,
            verbose=False,
        )
        if not unload_after_run:
            _LOADED_CACHE[cache_key] = llm

    try:
        try:
            resp = llm.create_chat_completion(  # type: ignore
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=max(0.0, float(temperature)),
                max_tokens=max(64, int(max_new_tokens)),
                response_format={"type": "json_object"},
            )
        except TypeError:
            resp = llm.create_chat_completion(  # type: ignore
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=max(0.0, float(temperature)),
                max_tokens=max(64, int(max_new_tokens)),
            )
        return str(resp["choices"][0]["message"]["content"]).strip()
    finally:
        if unload_after_run:
            _LOADED_CACHE.pop(cache_key, None)
            try:
                del llm
            except Exception:
                pass
            _cleanup_vram()


def _strip_thinking_output(raw_text: str) -> str:
    """Strip <think>...</think> blocks and orphan closing </think> prefixes from model output."""
    text = _THINK_TAG_RE.sub("", raw_text or "").strip()
    lower = text.lower()
    if "</think>" in lower:
        idx = lower.rfind("</think>")
        text = text[idx + len("</think>") :].strip()
    return text


def _call_with_supported_kwargs(fn: Any, *args: Any, **candidate_kwargs: Any) -> Any:
    """Invoke fn passing only keyword arguments accepted by its signature."""
    try:
        sig = inspect.signature(fn)
    except (TypeError, ValueError):
        return fn(*args)

    params = sig.parameters
    accepts_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
    if accepts_var_kw:
        return fn(*args, **candidate_kwargs)
    filtered = {k: v for k, v in candidate_kwargs.items() if k in params}
    return fn(*args, **filtered)


def _inspect_clip_tokenize_capabilities(clip: Any) -> Tuple[Dict[str, inspect.Parameter], bool, bool, bool]:
    """Inspect clip.tokenize AND its underlying ComfyUI clip.tokenizer.tokenize_with_weights
    to detect whether `system_prompt` or `llama_template` is genuinely supported.
    """
    tok_params: Dict[str, inspect.Parameter] = {}
    try:
        tok_params = dict(inspect.signature(clip.tokenize).parameters)
    except (TypeError, ValueError):
        tok_params = {}
    tok_accepts_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in tok_params.values())

    supports_system_prompt = "system_prompt" in tok_params
    supports_llama_template = "llama_template" in tok_params

    inner_tok = getattr(clip, "tokenizer", None)
    if inner_tok is not None:
        if hasattr(inner_tok, "llama_template"):
            supports_llama_template = True
        inner_fn = getattr(inner_tok, "tokenize_with_weights", None)
        if callable(inner_fn):
            try:
                inner_params = dict(inspect.signature(inner_fn).parameters)
                if "system_prompt" in inner_params:
                    supports_system_prompt = True
                if "llama_template" in inner_params:
                    supports_llama_template = True
            except (TypeError, ValueError):
                pass
        # Check common ComfyUI sub-tokenizer wrappers (e.g. clip.tokenizer.clip / qwen*)
        for attr_name in ("clip", "qwen", "qwen25_7b", "qwen3_4b", "qwen3_8b", "qwen3_5", "minimax", "gemma"):
            sub = getattr(inner_tok, attr_name, None)
            if sub is not None:
                if hasattr(sub, "llama_template"):
                    supports_llama_template = True
                sub_fn = getattr(sub, "tokenize_with_weights", None)
                if callable(sub_fn):
                    try:
                        sub_params = dict(inspect.signature(sub_fn).parameters)
                        if "system_prompt" in sub_params:
                            supports_system_prompt = True
                        if "llama_template" in sub_params:
                            supports_llama_template = True
                    except (TypeError, ValueError):
                        pass

    return tok_params, tok_accepts_var_kw, supports_system_prompt, supports_llama_template


def generate_from_comfy_clip(
    clip: Any,
    system_prompt: str,
    user_prompt: str,
    temperature: float = 0.35,
    max_new_tokens: int = 768,
    seed: int = 0,
    thinking: bool = False,
) -> str:
    """Generate text natively inside ComfyUI using a generative CLIP (e.g. Qwen3.5-9B via Load CLIP).

    Mirrors ComfyUI's built-in TextGenerate pipeline (`clip.tokenize` -> `clip.generate` -> `clip.decode`)
    with dynamic signature inspection and **kwargs support for ComfyUI's comfy.sd.CLIP.
    """
    if clip is None:
        raise ValueError(
            "No CLIP is connected to 'llm_clip'. Connect a Load CLIP node "
            "(e.g., qwen3.5_9b_w4a8_gptq.safetensors) or switch 'engine' to 'bypass_template'."
        )

    if not hasattr(clip, "generate") or not callable(getattr(clip, "generate")):
        raise RuntimeError(
            "The connected CLIP object does not support 'clip.generate()' (no text generation head). "
            "Use a generative model compatible with TextGenerate (e.g., qwen3.5_9b_w4a8_gptq.safetensors)."
        )

    sys_text = (system_prompt or "").strip()
    usr_text = (user_prompt or "").strip()

    # 1. Inspect both clip.tokenize and underlying clip.tokenizer.tokenize_with_weights
    tok_params, tok_accepts_var_kw, supports_sys, supports_llama = _inspect_clip_tokenize_capabilities(clip)
    has_inner_tokenizer = getattr(clip, "tokenizer", None) is not None

    safe_sys = sys_text.replace("{", "{{").replace("}", "}}")
    think_suffix = "" if thinking else "<think>\n\n</think>\n"
    llama_tpl = (
        f"<|im_start|>system\n{safe_sys}<|im_end|>\n"
        f"<|im_start|>user\n{{}}<|im_end|>\n"
        f"<|im_start|>assistant\n{think_suffix}"
    )

    if supports_sys:
        try:
            tokens = _call_with_supported_kwargs(
                clip.tokenize,
                usr_text,
                system_prompt=sys_text,
                thinking=thinking,
            )
        except TypeError:
            tokens = clip.tokenize(usr_text, system_prompt=sys_text)
    elif supports_llama or (tok_accepts_var_kw and not has_inner_tokenizer):
        try:
            tokens = _call_with_supported_kwargs(
                clip.tokenize,
                usr_text,
                llama_template=llama_tpl,
                thinking=thinking,
            )
        except TypeError:
            try:
                tokens = clip.tokenize(usr_text, llama_template=llama_tpl)
            except TypeError:
                combined = f"{sys_text}\n\n{usr_text}" if sys_text else usr_text
                tokens = clip.tokenize(combined)
    else:
        # Tokenizer does not declare system_prompt or llama_template: embed instructions directly in text
        combined = f"{sys_text}\n\n{usr_text}" if sys_text else usr_text
        try:
            tokens = _call_with_supported_kwargs(
                clip.tokenize,
                combined,
                thinking=thinking,
            )
        except TypeError:
            tokens = clip.tokenize(combined)

    # 2. Generate token IDs natively via ComfyUI's clip.generate(...)
    gen_params: Dict[str, inspect.Parameter] = {}
    try:
        gen_params = dict(inspect.signature(clip.generate).parameters)
    except (TypeError, ValueError):
        gen_params = {}

    do_sample = float(temperature) > 0.01
    max_len = max(64, int(max_new_tokens))
    gen_kwargs: Dict[str, Any] = {
        "do_sample": do_sample,
        "max_length": max_len,
        "seed": int(seed),
    }
    if "max_new_tokens" in gen_params and "max_length" not in gen_params:
        gen_kwargs.pop("max_length", None)
        gen_kwargs["max_new_tokens"] = max_len
    if "thinking" in gen_params:
        gen_kwargs["thinking"] = bool(thinking)
    if do_sample:
        gen_kwargs["temperature"] = float(temperature)
        gen_kwargs["top_p"] = 0.9
        gen_kwargs["top_k"] = 40
        gen_kwargs["repetition_penalty"] = 1.05

    with comfy_background_context():
        try:
            generated = _call_with_supported_kwargs(clip.generate, tokens, **gen_kwargs)
        except TypeError:
            minimal_kwargs: Dict[str, Any] = {
                "do_sample": do_sample,
                "max_length": max_len,
                "seed": int(seed),
            }
            if do_sample:
                minimal_kwargs["temperature"] = float(temperature)
            generated = _call_with_supported_kwargs(clip.generate, tokens, **minimal_kwargs)

        # 3. Decode generated IDs to string
        if isinstance(generated, str):
            return _strip_thinking_output(generated)

        if hasattr(clip, "decode") and callable(getattr(clip, "decode")):
            decoded = clip.decode(generated)
            if isinstance(decoded, (list, tuple)):
                return _strip_thinking_output("\n".join(str(x) for x in decoded))
            return _strip_thinking_output(str(decoded))

        # Fallback if a custom CLIP wrapper returns a tuple/dict with text
        if isinstance(generated, (list, tuple)) and generated:
            return _strip_thinking_output(str(generated[0]))
        return _strip_thinking_output(str(generated))


_VISION_SPECS_BY_CATEGORY: Dict[str, Dict[str, str]] = {
    "CHR": {
        "role_title": "Character & Costume Designer",
        "domain": "permanent physical identity and wardrobe of the character",
        "extract": (
            "apparent age, facial structure, eyes, hair (cut, texture, and natural color), "
            "build, permanent distinguishing traits (scars, freckles, tattoos), full outfit, "
            "clothing materials/cuts, and personal accessories of the character"
        ),
        "forbidden_domains": (
            "art style/medium/rendering (+STY), animation technique (+ANM), "
            "framing/shot size/camera angle/lens/composition (+FRM), camera movement (+MOV), "
            "lighting/time of day/atmosphere (+LIT), background/environment (@ENV), "
            "unworn external props (@OBJ), and transient facial expressions or poses (+EXP)"
        ),
        "ignore": (
            "COMPLETELY IGNORE drawing or photographic style, background/setting, ambient lighting, "
            "camera framing or lens, temporary pose, and fleeting expressions; describe only the character itself."
        ),
    },
    "ENV": {
        "role_title": "Art & Environment Director",
        "domain": "architecture, geography, and permanent physical elements of the setting",
        "extract": (
            "architecture, spatial layout, structures, vegetation, terrain, era, "
            "surface materials, fixed fixtures/props, and physical depth of the location"
        ),
        "forbidden_domains": (
            "characters or people (@CHR), expressions (+EXP), art style/medium/rendering (+STY), "
            "animation technique (+ANM), framing/shot size/camera angle/lens/composition (+FRM), "
            "camera movement (+MOV), and stylized lighting schemes (+LIT)"
        ),
        "ignore": (
            "IGNORE characters, transient poses or expressions, artistic style/technique, "
            "camera framing/lens, and stylized lighting; focus solely on describing the environment/location."
        ),
    },
    "OBJ": {
        "role_title": "Prop & Object Designer",
        "domain": "physical design, materials, and functional details of the object",
        "extract": (
            "exact shape, relative proportions, materials, finishes, texture, intrinsic material colors, "
            "wear and patina, engravings, inscriptions, mechanisms, and functional details of the object"
        ),
        "forbidden_domains": (
            "characters or hands holding it (@CHR), environment or background (@ENV), "
            "art style/medium/rendering (+STY), animation technique (+ANM), "
            "ambient lighting or scene shadows (+LIT), framing/shot size/lens/composition (+FRM), "
            "and camera movement (+MOV)"
        ),
        "ignore": (
            "IGNORE the rest of the setting, people present, ambient lighting, art style, "
            "and camera framing; describe exclusively the specified object."
        ),
    },
    "KFR": {
        "role_title": "Continuity & Storyboard Supervisor",
        "domain": "action and spatial arrangement of the keyframe for video continuity",
        "extract": (
            "exact spatial position of subjects in frame, frozen action or gesture, "
            "concrete interaction with objects and environment, and physical state of that key moment for video continuity"
        ),
        "forbidden_domains": (
            "art style/medium/palette (+STY), animation technique (+ANM), and lens/optical specs (+FRM)"
        ),
        "ignore": (
            "IGNORE visual style/artistic medium, animation technique, and optics; "
            "keep the description concrete and objective to connect the start and end of a shot."
        ),
    },
    "EXP": {
        "role_title": "Facial Expression & Acting Specialist",
        "domain": "facial expression and emotional state",
        "extract": (
            "precise facial expression (gaze direction, eye openness, brow tilt, "
            "mouth shape, tension in cheeks/jaw/forehead) and the exact emotion or gestural attitude conveyed"
        ),
        "forbidden_domains": (
            "permanent character identity (age, gender, hair, eye/skin color, wardrobe @CHR), "
            "setting/background (@ENV), objects (@OBJ), art style/medium (+STY/+ANM), "
            "lighting (+LIT), and framing/lens (+FRM/+MOV)"
        ),
        "ignore": (
            "IGNORE character identity (age, hair, clothes), wardrobe, setting, background, "
            "objects, art style, lighting, and framing; describe only facial expression and emotional state."
        ),
    },
    "LIT": {
        "role_title": "Director of Photography (Lighting)",
        "domain": "lighting setup, contrast, and color temperature",
        "extract": (
            "direction and quality of key light, rim/backlight, fill light, "
            "color temperature (warm/cool), contrast ratio, shadow density and falloff, "
            "specular highlights, and volumetric/atmospheric light behavior"
        ),
        "forbidden_domains": (
            "character identity and wardrobe (@CHR), environment architecture (@ENV), "
            "concrete objects (@OBJ), art style/medium (+STY/+ANM), "
            "shot size/angle/lens/composition (+FRM), camera motion (+MOV), and expressions (+EXP)"
        ),
        "ignore": (
            "IGNORE character identity, clothing, environment, story, object details, "
            "art style, and framing; describe only the lighting scheme and behavior."
        ),
    },
    "ANM": {
        "role_title": "Animation Director",
        "domain": "animation technique, linework, and motion cadence",
        "extract": (
            "animation technique (traditional 2D, stylized 3D, hybrid, stop-motion, rotoscope), "
            "linework/contour treatment and weight, shading style (cel-shaded, painterly, soft), "
            "animated surface finish, and sense of fluidity/cadence"
        ),
        "forbidden_domains": (
            "character identity or clothing (@CHR), environment/architecture (@ENV), objects (@OBJ), "
            "plot specifics, specific lighting setup (+LIT), framing/lens (+FRM), and expressions (+EXP)"
        ),
        "ignore": (
            "IGNORE concrete character identity, wardrobe, setting, specific lighting, "
            "framing, or scene story; describe only the animation style and language."
        ),
    },
    "MOV": {
        "role_title": "Camera & Motion Dynamics Coordinator",
        "domain": "camera motion dynamics and physical action energy",
        "extract": (
            "implied motion energy, direction, speed, and amplitude of movement or body action, "
            "cloth/hair/particle dynamics, and camera trajectory or motion feel"
        ),
        "forbidden_domains": (
            "static character identity and wardrobe (@CHR), background architecture or colors (@ENV), "
            "static objects (@OBJ), art style/palette (+STY/+ANM), lighting (+LIT), "
            "static lens or composition (+FRM), and expressions (+EXP)"
        ),
        "ignore": (
            "IGNORE static details of characters, wardrobe, background colors, visual style, and lighting; "
            "focus solely on dynamism, action, and sense of movement."
        ),
    },
    "FRM": {
        "role_title": "Director of Photography (Framing & Lens)",
        "domain": "framing, geometric composition, and camera optics",
        "extract": (
            "shot size (close-up, medium shot, wide shot, etc.), camera angle (high angle, low angle, "
            "eye-level, dutch tilt), geometric composition (rule of thirds, symmetry, leading lines, negative space, "
            "depth layers), apparent focal length, and depth of field/bokeh"
        ),
        "forbidden_domains": (
            "character identity, age, or wardrobe (@CHR), concrete environment architecture or materials (@ENV), "
            "specific objects (@OBJ), visual style/medium/palette (+STY/+ANM), "
            "lighting/time of day (+LIT), and facial expressions (+EXP)"
        ),
        "ignore": (
            "IGNORE who appears, character clothing, concrete environment materials, art style, "
            "lighting, and plot; describe only framing, optics, and geometric composition."
        ),
    },
    "STY": {
        "role_title": "Art Director (Visual Style)",
        "domain": "art direction, artistic medium, texture, and color palette",
        "extract": (
            "artistic medium or film stock (oil painting, watercolor, ink, comic book, 35mm anamorphic, engraving, stylized render), "
            "dominant color palette and color harmony, texture/grain/brushwork, level of stylization, and overall visual aesthetic"
        ),
        "forbidden_domains": (
            "character identity, wardrobe, or actions (@CHR), specific architecture or location (@ENV), "
            "concrete objects (@OBJ), shot size/angle/lens/composition (+FRM), "
            "camera movement (+MOV), and facial expressions (+EXP)"
        ),
        "ignore": (
            "IGNORE who appears, their clothing, the setting, objects, camera framing, and what action occurs; "
            "describe solely the art direction, visual technique, texture, and color palette."
        ),
    },
}

_VISION_FOCUS_BY_CATEGORY: Dict[str, str] = {
    k: v["extract"] for k, v in _VISION_SPECS_BY_CATEGORY.items()
}

_ROLE_SCOPE_HINTS: Dict[str, str] = {
    "face": "Focus on face, facial features, eyes, hair, and visible headwear without inventing unseen lower clothing.",
    "full_body": "Describe full-body silhouette, proportions, complete outfit, and visible footwear.",
    "firstframe": "Describe the initial state of the action and exact spatial layout of the opening frame.",
    "lastframe": "Describe the final state of the action and exact spatial layout of the closing frame.",
    "start_frame": "Describe the initial state of the action and exact spatial layout of the opening frame.",
    "end_frame": "Describe the final state of the action and exact spatial layout of the closing frame.",
}


def _get_category_vision_spec(category: str) -> Dict[str, str]:
    cat_up = (category or "CHR").strip().upper()
    return _VISION_SPECS_BY_CATEGORY.get(
        cat_up,
        {
            "role_title": "Art Director",
            "domain": f"attributes belonging to category {cat_up}",
            "extract": "the primary visual attributes belonging to this category",
            "forbidden_domains": "elements, styles, lighting, or framing outside this category",
            "ignore": "Do not include details irrelevant to this category.",
        },
    )


def analyze_image_with_comfy_clip(
    clip: Any,
    pil_image: Any,
    category: str = "CHR",
    role: str = "general",
    existing_description: str = "",
    element_name: str = "",
    temperature: float = 0.25,
    max_new_tokens: int = 384,
    seed: int = 0,
) -> str:
    """Describe a reference image using a multimodal ComfyUI CLIP (e.g. Qwen3.5-9B via Load CLIP).

    Enforces strict Domain Authority purity: extracts ONLY the visual attributes belonging to
    `category` (and `element_name`/`role` if given), pruning all out-of-domain attributes so
    elements never contradict dedicated +STY/+FRM/+LIT/+EXP/@ENV/@CHR definitions.
    When `existing_description` is provided, extracts only complementary in-domain details.
    """
    if clip is None:
        raise ValueError(
            "No multimodal CLIP is available. Connect a Load CLIP node (e.g., qwen3.5_9b_w4a8_gptq.safetensors) "
            "to the 'clip' input of ROS Story Hub."
        )
    if not hasattr(clip, "generate") or not callable(getattr(clip, "generate")):
        raise RuntimeError(
            "The connected CLIP does not support multimodal generation ('clip.generate'). "
            "Use a multimodal model such as qwen3.5_9b_w4a8_gptq.safetensors."
        )

    cat_up = (category or "CHR").strip().upper()
    spec = _get_category_vision_spec(cat_up)
    existing_clean = (existing_description or "").strip()
    name_hint = (element_name or "").strip()
    target_clause = f" named/focused on '{name_hint}'" if name_hint else ""
    role_norm = (role or "general").strip().lower()
    role_hint = _ROLE_SCOPE_HINTS.get(role_norm, "")
    role_clause = f" {role_hint}" if role_hint else ""

    system_prompt = (
        f"You are a {spec['role_title']} analyzing a reference image for a modular Story Bible.\n"
        f"DOMAIN AUTHORITY & PURITY ({cat_up} — {spec['domain']}):\n"
        f"- Extract EXCLUSIVELY: {spec['extract']}.{role_clause}\n"
        f"- FORBIDDEN TO MENTION (belong to other domains): {spec['forbidden_domains']}.\n"
        f"- {spec['ignore']}\n"
        "- Completely omit any trait outside your domain; do NOT mention it even to negate it "
        "(never write 'against a ... background', 'lit by...', 'in ... style', 'in a ... shot').\n"
        "- Describe only observable details in concrete, reusable, 100% model-agnostic language. "
        "No markdown, no bullet lists, no prefixes; return a single clean paragraph in English."
    )

    if existing_clean:
        user_prompt = (
            f"Analyze this additional reference image for the element{target_clause} "
            f"(category {cat_up}, role '{role_norm}').\n"
            f"Allowed domain ({cat_up}): {spec['extract']}.\n"
            f"Forbidden domains (OMIT COMPLETELY): {spec['forbidden_domains']}.\n"
            f"Existing description:\n\"{existing_clean}\"\n\n"
            "Return ONLY new or complementary details strictly within the "
            f"{cat_up} domain that are not already in the existing description, pruning any out-of-domain attributes."
        )
    else:
        user_prompt = (
            f"Analyze this reference image for the element{target_clause} "
            f"(category {cat_up}, role '{role_norm}').\n"
            f"Extract EXCLUSIVELY the {cat_up} domain: {spec['extract']}.\n"
            f"OMIT completely: {spec['forbidden_domains']}."
        )

    # Prepare downscaled ComfyUI IMAGE tensor [1, H, W, 3]
    prepared_img = resize_for_slot(pil_image, strategy="match_max_edge", max_edge=1024, multiple_of=16)
    img_tensor = pil_to_comfy_tensor(prepared_img)

    tok_params: Dict[str, inspect.Parameter] = {}
    try:
        tok_params = dict(inspect.signature(clip.tokenize).parameters)
    except (TypeError, ValueError):
        tok_params = {}

    images_kw: Dict[str, Any] = {}
    if "images" in tok_params or any(p.kind == inspect.Parameter.VAR_KEYWORD for p in tok_params.values()):
        images_kw["images"] = [img_tensor]
    elif "image" in tok_params:
        images_kw["image"] = img_tensor

    # Use ComfyUI's native VLM chat template so special vision tokens (<|vision_start|>, <|image_pad|>, etc.)
    # are injected automatically by Qwen3.5 / MiniMax / Gemma tokenizers without template mismatch.
    with comfy_background_context():
        if "system_prompt" in tok_params:
            tokens = _call_with_supported_kwargs(
                clip.tokenize,
                user_prompt,
                system_prompt=system_prompt,
                thinking=False,
                **images_kw,
            )
        else:
            combined = f"{system_prompt}\n\n{user_prompt}"
            tokens = _call_with_supported_kwargs(
                clip.tokenize,
                combined,
                thinking=False,
                **images_kw,
            )

        gen_params_v: Dict[str, inspect.Parameter] = {}
        try:
            gen_params_v = dict(inspect.signature(clip.generate).parameters)
        except (TypeError, ValueError):
            gen_params_v = {}

        do_sample = float(temperature) > 0.01
        max_len_v = max(64, int(max_new_tokens))
        gen_kwargs: Dict[str, Any] = {
            "do_sample": do_sample,
            "max_length": max_len_v,
            "seed": int(seed),
        }
        if "max_new_tokens" in gen_params_v and "max_length" not in gen_params_v:
            gen_kwargs.pop("max_length", None)
            gen_kwargs["max_new_tokens"] = max_len_v
        if "thinking" in gen_params_v:
            gen_kwargs["thinking"] = False
        if do_sample:
            gen_kwargs["temperature"] = float(temperature)
            gen_kwargs["top_p"] = 0.9
            gen_kwargs["repetition_penalty"] = 1.05

        try:
            generated = _call_with_supported_kwargs(clip.generate, tokens, **gen_kwargs)
        except TypeError:
            generated = _call_with_supported_kwargs(
                clip.generate,
                tokens,
                do_sample=do_sample,
                max_length=max_len_v,
                seed=int(seed),
            )

        if isinstance(generated, str):
            raw_out = generated
        elif hasattr(clip, "decode") and callable(getattr(clip, "decode")):
            decoded = clip.decode(generated)
            raw_out = "\n".join(str(x) for x in decoded) if isinstance(decoded, (list, tuple)) else str(decoded)
        elif isinstance(generated, (list, tuple)) and generated:
            raw_out = str(generated[0])
        else:
            raw_out = str(generated)

    cleaned = _strip_thinking_output(raw_out)
    return cleaned.strip('"').strip()


def enhance_description_with_comfy_clip(
    clip: Any,
    text: str,
    category: str = "CHR",
    name: str = "",
    temperature: float = 0.35,
    max_new_tokens: int = 384,
    seed: int = 0,
) -> str:
    """Expand and enrich a Story Raw element description using the connected ComfyUI CLIP (LLM-05).

    Preserves any nested @alias / +alias tokens intact and remains 100% model-agnostic.
    """
    if clip is None:
        raise ValueError(
            "No CLIP is connected. Connect a Load CLIP node (e.g., qwen3.5_9b_w4a8_gptq.safetensors) "
            "to the 'clip' input of ROS Story Hub."
        )
    if not hasattr(clip, "generate") or not callable(getattr(clip, "generate")):
        raise RuntimeError(
            "The connected CLIP does not support text generation ('clip.generate'). "
            "Use a generative model such as qwen3.5_9b_w4a8_gptq.safetensors."
        )

    draft = (text or "").strip()
    if not draft:
        raise ValueError("Write a brief idea in the description first before clicking 'Expand text'.")

    cat_up = (category or "CHR").strip().upper()
    spec = _get_category_vision_spec(cat_up)
    system_prompt = (
        f"You are a {spec['role_title']} writing a modular entry for a Story Bible.\n"
        f"DOMAIN AUTHORITY & PURITY ({cat_up} — {spec['domain']}):\n"
        f"- Expand and enrich ONLY attributes belonging to {cat_up}: {spec['extract']}.\n"
        f"- FORBIDDEN TO INVENT OR KEEP descriptive attributes from other domains: {spec['forbidden_domains']}.\n"
        f"- {spec['ignore']} If the draft contains plain-text descriptions from other domains that could cause inconsistencies, prune them.\n"
        "- STRICT MENTION RULE: If the draft contains explicit '@' or '+' references "
        "(e.g., @aria, @train, +neon_rim), YOU MUST keep them verbatim (exact text and prefix) in the expanded output.\n"
        "- Return a single concrete, reusable, 100% model-agnostic paragraph in the same language as the input draft, with no explanations or surrounding quotes."
    )
    user_prompt = (
        f"Element category: {cat_up} ({spec['domain']})\n"
        f"Name: {name or cat_up}\n"
        f"Allowed domain: {spec['extract']}\n"
        f"Forbidden domains (prune / do not invent): {spec['forbidden_domains']}\n"
        f"Original draft to expand:\n{draft}\n\n"
        "Return ONLY the expanded description pruned to this element's domain:"
    )

    raw_out = generate_from_comfy_clip(
        clip=clip,
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        temperature=temperature,
        max_new_tokens=max_new_tokens,
        seed=seed,
        thinking=False,
    )
    cleaned = _strip_thinking_output(raw_out)
    return cleaned.strip('"').strip()
