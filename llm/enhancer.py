"""Local LLM prompt enhancer & deterministic dual-treatment compiler (NOD-02 core)."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from .cache import PromptCache
from .local_loader import (
    generate_from_comfy_clip,
    generate_local_gguf,
    generate_local_transformers,
    resolve_local_model_path,
)
from .profiles import (
    ProfileRegistry,
    build_domain_authorities,
    build_llm_messages,
    build_priority_hierarchy,
    format_slot_map_text,
    plan_image_slots,
)

LocalRunnerFn = Callable[[str, str], str]
_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL | re.IGNORECASE)
_ANY_FENCE_RE = re.compile(r"^```[a-zA-Z0-9_-]*\s*(.*?)\s*```$", re.DOTALL)
_THINK_BLOCK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_JSON_POS_FALLBACK_RE = re.compile(r'"positive"\s*:\s*"((?:\\.|[^"\\])*)"', re.DOTALL)
_JSON_NEG_FALLBACK_RE = re.compile(r'"negative"\s*:\s*"((?:\\.|[^"\\])*)"', re.DOTALL)


def _unescape_json_fragment(raw: str) -> str:
    try:
        return json.loads(f'"{raw}"', strict=False)
    except Exception:
        return raw.replace('\\n', '\n').replace('\\"', '"').replace('\\\\', '\\')


def parse_llm_json_response(raw_text: str, supports_negative: bool) -> Tuple[str, str]:
    """Robustly extract (positive, negative) from local LLM output (handles Qwen3 <think> blocks
    and literal multiline strings inside JSON values).
    """
    text = _THINK_BLOCK_RE.sub("", raw_text or "").strip()
    lower = text.lower()
    if "</think>" in lower:
        # Handle orphan closing </think> when opening <think> was injected by chat template
        idx = lower.rfind("</think>")
        text = text[idx + len("</think>") :].strip()
        lower = text.lower()
    if "<think>" in lower:
        # Strip unclosed thinking block if model hit token limit mid-thought
        idx = lower.find("<think>")
        if idx == 0:
            text = ""
        else:
            text = text[:idx].strip()
    if not text:
        return "", ""

    candidates = []
    fenced = _JSON_FENCE_RE.search(text)
    if fenced:
        candidates.append(fenced.group(1))
    if text.startswith("{") and text.endswith("}"):
        candidates.append(text)
    else:
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end > start:
            candidates.append(text[start : end + 1])

    for cand in candidates:
        try:
            obj = json.loads(cand, strict=False)
            if isinstance(obj, dict) and "positive" in obj:
                pos = str(obj.get("positive") or "").strip()
                neg = str(obj.get("negative") or "").strip() if supports_negative else ""
                return pos, neg
        except Exception:
            continue

    # Regex fallback for slightly malformed or token-truncated JSON objects
    pos_match = _JSON_POS_FALLBACK_RE.search(text)
    if pos_match:
        pos = _unescape_json_fragment(pos_match.group(1)).strip()
        neg = ""
        if supports_negative:
            neg_match = _JSON_NEG_FALLBACK_RE.search(text)
            if neg_match:
                neg = _unescape_json_fragment(neg_match.group(1)).strip()
        return pos, neg

    # Graceful fallback: small local models sometimes return plain prompt prose directly
    plain_fenced = _ANY_FENCE_RE.match(text)
    if plain_fenced:
        text = plain_fenced.group(1).strip()
    return text, ""


def compile_bypass_template(
    story_bundle: Dict[str, Any],
    profile: Dict[str, Any],
    slot_plan: List[Dict[str, Any]],
    custom_instructions: str = "",
) -> Tuple[str, str]:
    """Deterministic 0-VRAM compiler obeying profile.text_treatment and slot_plan."""
    text_t = profile["text_treatment"]
    fmt = str(text_t.get("format") or "natural_language").lower()
    supports_neg = bool(text_t.get("supports_negative", True))
    supports_audio = bool(text_t.get("supports_audio", False))
    required_sections = list(text_t.get("required_sections") or [])

    hierarchy = build_priority_hierarchy(story_bundle, slot_plan=slot_plan)
    avoid_list = list(story_bundle.get("avoid_list") or [])
    audio_notes = list(story_bundle.get("audio_notes") or [])

    # Map element_code -> assigned inline tag (e.g. CHR-001 -> <Picture 1>)
    code_to_tag: Dict[str, str] = {}
    for s in slot_plan:
        if s.get("has_inline_tag") and s["element_code"] not in code_to_tag:
            code_to_tag[s["element_code"]] = s["tag"]

    # Build clean scene sentence replacing [CODE] with <Picture N> when inline tags apply
    scene_line = str(story_bundle.get("clean_prompt") or story_bundle.get("raw_prompt") or "").strip()
    for code, tag in code_to_tag.items():
        scene_line = scene_line.replace(f"[{code}]", f"({tag})")
    # Strip remaining [CODE] brackets for natural prose
    scene_line = re.sub(r"\s*\[[A-Z]{3}-\d{3,}\]", "", scene_line).strip()

    negative = ", ".join(avoid_list) if (supports_neg and avoid_list) else ""

    if fmt == "structured_blocks":
        blocks: List[str] = []

        if "[subject_definitions]" in required_sections:
            subj_lines = ["[subject_definitions]"]
            if slot_plan:
                for s in slot_plan:
                    subj_lines.append(s["binding_line"])
            else:
                for item in hierarchy:
                    subj_lines.append(f"{item['name']} ({item['category']}): {item['description']}")
            blocks.append("\n".join(subj_lines))

        desc_parts: List[str] = []
        if scene_line:
            desc_parts.append(f"[Shot 1] {scene_line}")
        for item in hierarchy:
            if not item.get("description"):
                continue
            if item["prefix"] == "@":
                tag_prefix = f"{code_to_tag[item['code']]} " if item["code"] in code_to_tag else ""
                desc_parts.append(f"{tag_prefix}{item['name']}: {item['description']}")
            else:
                desc_parts.append(f"{item['description']}")
        if custom_instructions and custom_instructions.strip():
            desc_parts.append(custom_instructions.strip())

        if "[detailed_description]" in required_sections:
            blocks.append("[detailed_description]\n" + " ".join(desc_parts).strip())
        else:
            blocks.append(" ".join(desc_parts).strip())

        if supports_audio and "[overall_soundscape]" in required_sections:
            sound_text = "; ".join(audio_notes) if audio_notes else "Natural ambient environmental acoustics matching the scene."
            blocks.append(f"[overall_soundscape]\n{sound_text}")

        if supports_audio and "[non_diegetic_music]" in required_sections:
            blocks.append("[non_diegetic_music]\nN/A")

        return "\n\n".join(blocks).strip(), negative

    if fmt == "tag_based":
        chunks: List[str] = []
        if scene_line:
            chunks.append(scene_line)
        for item in hierarchy:
            if item.get("description"):
                chunks.append(item["description"])
        if custom_instructions and custom_instructions.strip():
            chunks.append(custom_instructions.strip())
        return ", ".join(c.strip().rstrip(".") for c in chunks if c.strip()), negative

    # Default: natural_language
    prose: List[str] = []
    inline_bindings = [s["binding_line"].rstrip(".") + "." for s in slot_plan if s.get("has_inline_tag")]
    if inline_bindings:
        prose.extend(inline_bindings)
    if scene_line:
        prose.append(scene_line.rstrip(".") + ".")
    for item in hierarchy:
        desc = (item.get("description") or "").strip().rstrip(".")
        if not desc:
            continue
        if item["prefix"] == "@":
            prose.append(f"{item['name']} — {desc}.")
        else:
            prose.append(f"{desc}.")
    if custom_instructions and custom_instructions.strip():
        prose.append(custom_instructions.strip().rstrip(".") + ".")
    return " ".join(prose).strip(), negative


def enhance_story_bundle(
    story_bundle: Dict[str, Any],
    profile_id: str,
    profiles_dir: str | Path,
    cache_file: str | Path,
    engine: str = "bypass_template",
    llm_clip: Any = None,
    system_prompt: str = "",
    local_model: str = "",
    device: str = "auto",
    quantization: str = "auto",
    unload_after_run: bool = True,
    temperature: float = 0.35,
    max_new_tokens: int = 768,
    seed: int = 0,
    use_cache: bool = True,
    force_refresh: bool = False,
    custom_instructions: str = "",
    repo_root: Optional[Path] = None,
    local_runner: Optional[LocalRunnerFn] = None,
) -> Dict[str, Any]:
    """Compile a ROS_STORY_BUNDLE into a ROS_ENHANCED_BUNDLE using ComfyUI CLIP generate_text, local LLM, or bypass_template."""
    registry = ProfileRegistry(profiles_dir)
    profile = registry.get_profile(profile_id)
    slot_plan = plan_image_slots(story_bundle, profile)
    slot_map_text = format_slot_map_text(slot_plan)
    text_t = profile["text_treatment"]

    effective_system_prompt = (
        system_prompt.strip()
        if isinstance(system_prompt, str) and system_prompt.strip()
        else str(text_t.get("system_prompt") or "").strip()
    )

    hierarchy = build_priority_hierarchy(story_bundle, slot_plan=slot_plan)
    domain_authorities = build_domain_authorities(hierarchy)
    cache = PromptCache(cache_file)
    cache_key = PromptCache.compute_key(
        {
            "builder_version": "3",
            "profile": profile,
            "engine": engine,
            "system_prompt": effective_system_prompt,
            "local_model": local_model,
            "temperature": round(float(temperature), 3),
            "seed": int(seed) if float(temperature) > 0.01 else 0,
            "custom_instructions": custom_instructions.strip(),
            "raw_prompt": story_bundle.get("raw_prompt", ""),
            "domain_authorities": {k: v["code"] for k, v in domain_authorities.items()},
            "hierarchy_codes": [(h["code"], h["rank"], h["weight"]) for h in hierarchy],
            "entities": story_bundle.get("entities", []),
            "modifiers": story_bundle.get("modifiers", []),
            "avoid_list": story_bundle.get("avoid_list", []),
            "audio_notes": story_bundle.get("audio_notes", []),
            "slot_plan": [
                {
                    "slot": s["slot"],
                    "tag": s["tag"],
                    "element_code": s["element_code"],
                    "role": s["role"],
                    "caption": s["caption"],
                }
                for s in slot_plan
            ],
        }
    )

    cache_hit = False
    llm_invoked = False
    raw_llm_output = ""
    positive = ""
    negative = ""

    if use_cache and not force_refresh:
        cached_val = cache.get(cache_key)
        if cached_val is not None:
            positive = str(cached_val.get("positive_prompt") or "")
            negative = str(cached_val.get("negative_prompt") or "")
            cache_hit = True

    if not cache_hit:
        eng = (engine or "bypass_template").strip().lower()
        if eng == "bypass_template":
            positive, negative = compile_bypass_template(
                story_bundle=story_bundle,
                profile=profile,
                slot_plan=slot_plan,
                custom_instructions=custom_instructions,
            )
        else:
            llm_invoked = True
            built_system, user_prompt = build_llm_messages(
                story_bundle=story_bundle,
                profile=profile,
                slot_plan=slot_plan,
                custom_instructions=custom_instructions,
                system_prompt_override=effective_system_prompt,
            )
            if local_runner is not None:
                raw_llm_output = local_runner(built_system, user_prompt)
            elif eng == "comfy_clip_llm":
                raw_llm_output = generate_from_comfy_clip(
                    clip=llm_clip,
                    system_prompt=built_system,
                    user_prompt=user_prompt,
                    temperature=temperature,
                    max_new_tokens=max_new_tokens,
                    seed=seed,
                    thinking=False,
                )
            elif eng == "transformers_local":
                mpath = resolve_local_model_path(local_model, repo_root=repo_root)
                raw_llm_output = generate_local_transformers(
                    model_path=mpath,
                    system_prompt=built_system,
                    user_prompt=user_prompt,
                    device=device,
                    quantization=quantization,
                    temperature=temperature,
                    max_new_tokens=max_new_tokens,
                    unload_after_run=unload_after_run,
                )
            elif eng == "gguf_local":
                mpath = resolve_local_model_path(local_model, repo_root=repo_root)
                raw_llm_output = generate_local_gguf(
                    model_path=mpath,
                    system_prompt=built_system,
                    user_prompt=user_prompt,
                    device=device,
                    temperature=temperature,
                    max_new_tokens=max_new_tokens,
                    unload_after_run=unload_after_run,
                )
            else:
                raise ValueError(
                    f"Unsupported local engine '{engine}'. Valid options: "
                    "'comfy_clip_llm', 'bypass_template', 'transformers_local', 'gguf_local'."
                )

            positive, negative = parse_llm_json_response(
                raw_llm_output,
                supports_negative=bool(text_t.get("supports_negative", True)),
            )

        if use_cache:
            cache.set(
                cache_key,
                {
                    "positive_prompt": positive,
                    "negative_prompt": negative,
                },
            )

    return {
        "schema_version": "1.0",
        "bundle_type": "ROS_ENHANCED_BUNDLE",
        "profile_id": profile["profile_id"],
        "profile_name": profile["display_name"],
        "engine": engine,
        "llm_invoked": llm_invoked,
        "system_prompt_used": effective_system_prompt,
        "cache_hit": cache_hit,
        "cache_key": cache_key[:16],
        "positive_prompt": positive,
        "negative_prompt": negative,
        "slot_plan": slot_plan,
        "slot_map_text": slot_map_text,
        "text_treatment": text_t,
        "image_treatment": profile["image_treatment"],
        "diagnostics": list(story_bundle.get("diagnostics") or []),
        "raw_llm_output": raw_llm_output,
    }
