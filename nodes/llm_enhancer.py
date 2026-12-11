"""NOD-02: ROS_LLMEnhancer — Native ComfyUI CLIP generate_text & local LLM orchestrator
governed by dual-treatment JSON profiles (text_treatment + image_treatment).
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Tuple

try:
    from ..core.clip_registry import get_active_clip, register_active_clip
    from ..llm.enhancer import enhance_story_bundle
    from ..llm.local_loader import NO_LOCAL_MODEL_SENTINEL, discover_local_models
    from ..llm.profiles import ProfileRegistry
except ImportError:
    from core.clip_registry import get_active_clip, register_active_clip
    from llm.enhancer import enhance_story_bundle
    from llm.local_loader import NO_LOCAL_MODEL_SENTINEL, discover_local_models
    from llm.profiles import ProfileRegistry
from .paths import LLM_CACHE_FILE, PROFILES_DIR, REPO_ROOT


def _list_profile_choices() -> List[str]:
    return ProfileRegistry(PROFILES_DIR).list_profile_ids()


def _default_system_prompt(profile_id: str) -> str:
    try:
        profile = ProfileRegistry(PROFILES_DIR).get_profile(profile_id)
        return str(profile["text_treatment"].get("system_prompt") or "")
    except Exception:
        return ""


def _list_local_model_choices() -> List[str]:
    catalog = discover_local_models(repo_root=REPO_ROOT)
    choices = list(catalog.keys())
    if NO_LOCAL_MODEL_SENTINEL not in choices:
        choices.insert(0, NO_LOCAL_MODEL_SENTINEL)
    return choices


class ROS_LLMEnhancer:
    """NOD-02: Adapts a model-agnostic ROS_STORY_BUNDLE using ComfyUI Load CLIP (generate_text) or local LLM."""

    CATEGORY = "RawOrganizerStory"
    FUNCTION = "run"
    RETURN_TYPES = ("ROS_BUNDLE", "STRING", "STRING", "STRING", "STRING")
    RETURN_NAMES = (
        "enhanced_bundle",
        "positive_prompt",
        "negative_prompt",
        "slot_map_text",
        "debug_json",
    )

    @classmethod
    def INPUT_TYPES(cls) -> Dict[str, Any]:
        profiles = _list_profile_choices()
        models = _list_local_model_choices()
        default_profile = profiles[0]
        return {
            "required": {
                "story_bundle": ("ROS_BUNDLE",),
                "target_profile": (profiles, {"default": default_profile}),
                "engine": (
                    ["comfy_clip_llm", "bypass_template", "transformers_local", "gguf_local"],
                    {"default": "comfy_clip_llm"},
                ),
                "system_prompt": (
                    "STRING",
                    {
                        "multiline": True,
                        "default": _default_system_prompt(default_profile),
                        "placeholder": "Automatically loaded when target_profile changes; you can edit it freely...",
                    },
                ),
                "temperature": ("FLOAT", {"default": 0.35, "min": 0.0, "max": 1.5, "step": 0.05}),
                "max_new_tokens": ("INT", {"default": 768, "min": 128, "max": 4096, "step": 64}),
                "seed": ("INT", {"default": 0, "min": 0, "max": 0xFFFFFFFFFFFFFFFF}),
                "use_cache": ("BOOLEAN", {"default": True}),
                "force_refresh": ("BOOLEAN", {"default": False}),
            },
            "optional": {
                "llm_clip": ("CLIP",),
                "custom_instructions": (
                    "STRING",
                    {
                        "multiline": True,
                        "default": "",
                        "placeholder": "Optional scene-specific extra instructions...",
                    },
                ),
                "local_model": (models, {"default": models[0]}),
                "device": (["auto", "cuda", "cpu"], {"default": "auto"}),
                "quantization": (["auto", "bf16", "fp16", "4bit"], {"default": "auto"}),
                "unload_after_run": ("BOOLEAN", {"default": True}),
            },
        }

    @classmethod
    def VALIDATE_INPUTS(
        cls,
        target_profile: str,
        engine: str = "comfy_clip_llm",
        local_model: str = NO_LOCAL_MODEL_SENTINEL,
    ):
        """Allow dynamic profiles and ignore unused local_model when using comfy_clip_llm or bypass_template."""
        try:
            ProfileRegistry(PROFILES_DIR).get_profile(target_profile)
        except Exception as exc:
            return f"Invalid profile '{target_profile}': {exc}"

        if engine in ("transformers_local", "gguf_local"):
            valid_models = _list_local_model_choices()
            if local_model not in valid_models and not (local_model and local_model != NO_LOCAL_MODEL_SENTINEL):
                return f"Local model unavailable: '{local_model}'. Select one or switch engine='comfy_clip_llm'."

        return True

    @classmethod
    def IS_CHANGED(
        cls,
        force_refresh: bool = False,
        **kwargs: Any,
    ):
        if force_refresh:
            return float("nan")
        return ""

    def run(
        self,
        story_bundle: Dict[str, Any],
        target_profile: str,
        engine: str = "comfy_clip_llm",
        system_prompt: str = "",
        temperature: float = 0.35,
        max_new_tokens: int = 768,
        seed: int = 0,
        use_cache: bool = True,
        force_refresh: bool = False,
        llm_clip: Any = None,
        custom_instructions: str = "",
        local_model: str = NO_LOCAL_MODEL_SENTINEL,
        device: str = "auto",
        quantization: str = "auto",
        unload_after_run: bool = True,
    ) -> Tuple[Dict[str, Any], str, str, str, str]:
        effective_clip = llm_clip
        clip_source = "none"
        if effective_clip is not None:
            register_active_clip(effective_clip)
            clip_source = "node_input"
        elif (engine or "").strip().lower() == "comfy_clip_llm":
            effective_clip = get_active_clip()
            if effective_clip is not None:
                clip_source = "active_registry"

        enhanced = enhance_story_bundle(
            story_bundle=story_bundle,
            profile_id=target_profile,
            profiles_dir=PROFILES_DIR,
            cache_file=LLM_CACHE_FILE,
            engine=engine,
            llm_clip=effective_clip,
            system_prompt=system_prompt,
            local_model=local_model,
            device=device,
            quantization=quantization,
            unload_after_run=unload_after_run,
            temperature=temperature,
            max_new_tokens=max_new_tokens,
            seed=seed,
            use_cache=use_cache,
            force_refresh=force_refresh,
            custom_instructions=custom_instructions,
            repo_root=REPO_ROOT,
        )

        raw_out = str(enhanced.get("raw_llm_output") or "")
        print(
            f"[ROS_LLMEnhancer] profile={enhanced['profile_id']} engine={enhanced['engine']} "
            f"llm_invoked={enhanced.get('llm_invoked')} cache_hit={enhanced['cache_hit']} "
            f"clip_source={clip_source} slots={len(enhanced['slot_plan'])} "
            f"positive_chars={len(enhanced['positive_prompt'])} raw_chars={len(raw_out)}"
        )

        debug_summary = json.dumps(
            {
                "profile_id": enhanced["profile_id"],
                "engine": enhanced["engine"],
                "llm_invoked": enhanced.get("llm_invoked", False),
                "clip_source": clip_source,
                "cache_hit": enhanced["cache_hit"],
                "cache_key": enhanced["cache_key"],
                "active_slots": len(enhanced["slot_plan"]),
                "positive_chars": len(enhanced["positive_prompt"]),
                "raw_llm_output_preview": raw_out[:500],
                "image_treatment": enhanced["image_treatment"],
                "diagnostics": enhanced["diagnostics"],
            },
            indent=2,
            ensure_ascii=False,
        )

        return (
            enhanced,
            enhanced["positive_prompt"],
            enhanced["negative_prompt"],
            enhanced["slot_map_text"],
            debug_summary,
        )
