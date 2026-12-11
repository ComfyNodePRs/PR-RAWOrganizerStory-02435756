"""NOD-03: ROS_ModelBridge — Universal output bridge for CLIP conditioning, STRING prompts,
1..9 indexed reference slots (MiniMax H3 <Picture 1..9> sync), and normalized batch output.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    from ..core.image_utils import (
        build_normalized_batch,
        comfy_tensor_to_pil_list,
        load_image_pil,
        make_black_placeholder,
        pil_to_comfy_tensor,
        resize_for_slot,
    )
    from ..llm.profiles import DEFAULT_IMAGE_TREATMENT, ProfileRegistry, format_slot_map_text, plan_image_slots
except ImportError:
    from core.image_utils import (
        build_normalized_batch,
        comfy_tensor_to_pil_list,
        load_image_pil,
        make_black_placeholder,
        pil_to_comfy_tensor,
        resize_for_slot,
    )
    from llm.profiles import DEFAULT_IMAGE_TREATMENT, ProfileRegistry, format_slot_map_text, plan_image_slots
from .paths import PROFILES_DIR


def _encode_with_clip(clip: Any, text: str) -> Any:
    """Encode prompt string with any standard ComfyUI CLIP object."""
    if clip is None:
        return None
    tokens = clip.tokenize(text or "")
    if hasattr(clip, "encode_from_tokens_scheduled"):
        return clip.encode_from_tokens_scheduled(tokens)
    cond, pooled = clip.encode_from_tokens(tokens, return_pooled=True)
    return [[cond, {"pooled_output": pooled}]]


def _ensure_reference_bindings_in_prompt(
    positive_prompt: str,
    loaded_slots: List[Dict[str, Any]],
    text_treatment: Dict[str, Any],
    inject_ref_tags: str = "profile_default",
) -> str:
    """Guarantee that active reference slots (ref_image_1..N) are explicitly referenced
    in positive_prompt whenever enabled by the profile or `inject_ref_tags`.
    """
    mode = (inject_ref_tags or "profile_default").strip().lower()
    if mode == "never" or not loaded_slots:
        return positive_prompt

    ref_tag_tpl = str(text_treatment.get("reference_tag_template") or "").strip()
    if mode == "profile_default" and not ref_tag_tpl:
        return positive_prompt

    effective_tpl = ref_tag_tpl or "reference image {index}"
    prompt_text = positive_prompt or ""
    prompt_lower = prompt_text.lower()

    missing_lines: List[str] = []
    for idx, item in enumerate(loaded_slots, start=1):
        tag = str(item.get("tag") or "").strip() if ref_tag_tpl else ""
        if not tag:
            try:
                tag = effective_tpl.format(index=idx)
            except Exception:
                tag = f"reference image {idx}"

        if tag.lower() in prompt_lower:
            continue

        binding_line = str(item.get("binding_line") or "").strip()
        if binding_line and tag.lower() in binding_line.lower():
            line = binding_line
        else:
            name = str(item.get("element_name") or item.get("element_code") or f"Reference {idx}").strip()
            cat = str(item.get("category") or "").strip()
            role = str(item.get("role") or "general").strip()
            meta = f"{cat}, {role}" if cat else role
            line = f"Use {tag} for {name} ({meta})"
        missing_lines.append(line)

    if not missing_lines:
        return prompt_text

    fmt = str(text_treatment.get("format") or "natural_language").strip().lower()
    required_sections = list(text_treatment.get("required_sections") or [])

    if fmt == "structured_blocks":
        header = "[subject_definitions]"
        if header in prompt_text:
            pos = prompt_text.index(header) + len(header)
            insert_block = "\n" + "\n".join(missing_lines)
            return prompt_text[:pos] + insert_block + prompt_text[pos:]
        if header in required_sections:
            block = header + "\n" + "\n".join(missing_lines)
            return f"{block}\n\n{prompt_text}".strip()

    prefix = " ".join(line.rstrip(".") + "." for line in missing_lines)
    if not prompt_text.strip():
        return prefix
    return f"{prefix} {prompt_text.lstrip()}"


def execute_model_bridge(
    bundle: Dict[str, Any],
    clip: Any = None,
    override_ref_images: Any = None,
    empty_slot_override: str = "profile_default",
    inject_ref_tags: str = "profile_default",
    profiles_dir: Path = PROFILES_DIR,
) -> Tuple[Any, ...]:
    """Pure execution helper for ROS_ModelBridge (also directly testable outside ComfyUI)."""
    btype = bundle.get("bundle_type", "")

    if btype == "ROS_ENHANCED_BUNDLE":
        positive_prompt = str(bundle.get("positive_prompt") or "")
        negative_prompt = str(bundle.get("negative_prompt") or "")
        slot_plan: List[Dict[str, Any]] = list(bundle.get("slot_plan") or [])
        slot_map_text = str(bundle.get("slot_map_text") or format_slot_map_text(slot_plan))
        text_t: Dict[str, Any] = dict(bundle.get("text_treatment") or {})
        img_t: Dict[str, Any] = dict(DEFAULT_IMAGE_TREATMENT)
        if isinstance(bundle.get("image_treatment"), dict):
            img_t.update(bundle["image_treatment"])
    else:
        # Direct connection from NOD-01 (ROS_StoryHub) skipping NOD-02
        registry = ProfileRegistry(profiles_dir)
        try:
            generic = registry.get_profile("generic")
        except Exception:
            generic = {"text_treatment": {}, "image_treatment": dict(DEFAULT_IMAGE_TREATMENT)}
        positive_prompt = str(bundle.get("expanded_text") or bundle.get("raw_prompt") or "")
        negative_prompt = ", ".join(bundle.get("avoid_list") or [])
        slot_plan = plan_image_slots(bundle, generic)
        slot_map_text = format_slot_map_text(slot_plan)
        text_t = dict(generic.get("text_treatment") or {})
        img_t = dict(generic["image_treatment"])

    # 1. Load reference PIL images (from override_ref_images or slot_plan paths)
    slot_strategy = str(img_t.get("slot_resize_strategy") or "native")
    slot_max_edge = int(img_t.get("slot_max_edge", 0))
    slot_multiple = int(img_t.get("slot_multiple_of", 1))
    batch_strategy = str(img_t.get("batch_strategy") or "pad_uniform")
    batch_w = int(img_t.get("batch_width", 1024))
    batch_h = int(img_t.get("batch_height", 1024))

    empty_policy = str(img_t.get("empty_slot_policy") or "none")
    if empty_slot_override in ("none", "black_64px"):
        empty_policy = empty_slot_override

    raw_pil_list = []
    loaded_slots: List[Dict[str, Any]] = []
    ref_tag_tpl = str(text_t.get("reference_tag_template") or "").strip()

    if override_ref_images is not None:
        raw_pil_list = comfy_tensor_to_pil_list(override_ref_images)[:9]
        for idx in range(1, len(raw_pil_list) + 1):
            tag = ref_tag_tpl.format(index=idx) if ref_tag_tpl else f"Ref {idx}"
            loaded_slots.append(
                {
                    "slot": idx,
                    "tag": tag,
                    "element_code": f"OVERRIDE-{idx:02d}",
                    "element_name": f"Override Reference {idx}",
                    "category": "",
                    "role": "override",
                    "weight": 1.0,
                    "binding_line": f"Use {tag} for Override Reference {idx}",
                }
            )
        slot_map_text = format_slot_map_text(loaded_slots)
    else:
        for item in slot_plan[:9]:
            abs_path = Path(str(item.get("abs_path") or ""))
            if abs_path.is_file():
                try:
                    raw_pil_list.append(load_image_pil(abs_path))
                    loaded_slots.append(item)
                except Exception:
                    continue

    # 2. Ensure active reference image callouts are present in positive_prompt before CLIP encoding
    positive_prompt = _ensure_reference_bindings_in_prompt(
        positive_prompt=positive_prompt,
        loaded_slots=loaded_slots,
        text_treatment=text_t,
        inject_ref_tags=inject_ref_tags,
    )

    # 3. Optional CLIP conditioning (CON-02)
    positive_cond = _encode_with_clip(clip, positive_prompt) if clip is not None else None
    negative_cond = _encode_with_clip(clip, negative_prompt) if clip is not None else None

    # 4. Build 9 individual reference slots respecting profile image_treatment (CON-01)
    ref_slots: List[Any] = [None] * 9
    for idx, pil_img in enumerate(raw_pil_list[:9]):
        processed = resize_for_slot(
            pil_img,
            strategy=slot_strategy,
            max_edge=slot_max_edge,
            multiple_of=slot_multiple,
            target_width=batch_w,
            target_height=batch_h,
        )
        ref_slots[idx] = pil_to_comfy_tensor(processed)

    if empty_policy == "black_64px":
        placeholder = make_black_placeholder(64, 64)
        ref_slots = [s if s is not None else placeholder for s in ref_slots]

    # 5. Build normalized uniform batch for IP-Adapter / Flux Redux / ControlNet
    all_refs_batch = None
    if raw_pil_list:
        all_refs_batch = build_normalized_batch(
            raw_pil_list,
            strategy=batch_strategy,
            width=batch_w,
            height=batch_h,
            multiple_of=max(1, min(slot_multiple, 32)),
        )

    return (
        positive_prompt,
        negative_prompt,
        positive_cond,
        negative_cond,
        ref_slots[0],
        ref_slots[1],
        ref_slots[2],
        ref_slots[3],
        ref_slots[4],
        ref_slots[5],
        ref_slots[6],
        ref_slots[7],
        ref_slots[8],
        all_refs_batch,
        slot_map_text,
    )


class ROS_ModelBridge:
    """NOD-03: Universal conditioning + 1..9 reference slot router + normalized batch bridge."""

    CATEGORY = "RawOrganizerStory"
    FUNCTION = "run"
    RETURN_TYPES = (
        "STRING",
        "STRING",
        "CONDITIONING",
        "CONDITIONING",
        "IMAGE",
        "IMAGE",
        "IMAGE",
        "IMAGE",
        "IMAGE",
        "IMAGE",
        "IMAGE",
        "IMAGE",
        "IMAGE",
        "IMAGE",
        "STRING",
    )
    RETURN_NAMES = (
        "positive_prompt",
        "negative_prompt",
        "positive_cond",
        "negative_cond",
        "ref_image_1",
        "ref_image_2",
        "ref_image_3",
        "ref_image_4",
        "ref_image_5",
        "ref_image_6",
        "ref_image_7",
        "ref_image_8",
        "ref_image_9",
        "all_refs_batch",
        "slot_map_text",
    )

    @classmethod
    def INPUT_TYPES(cls) -> Dict[str, Any]:
        return {
            "required": {
                "bundle": ("ROS_BUNDLE",),
            },
            "optional": {
                "clip": ("CLIP",),
                "override_ref_images": ("IMAGE",),
                "empty_slot_override": (
                    ["profile_default", "none", "black_64px"],
                    {"default": "profile_default"},
                ),
                "inject_ref_tags": (
                    ["profile_default", "always", "never"],
                    {"default": "profile_default"},
                ),
            },
        }

    def run(
        self,
        bundle: Dict[str, Any],
        clip: Any = None,
        override_ref_images: Any = None,
        empty_slot_override: str = "profile_default",
        inject_ref_tags: str = "profile_default",
    ) -> Tuple[Any, ...]:
        return execute_model_bridge(
            bundle=bundle,
            clip=clip,
            override_ref_images=override_ref_images,
            empty_slot_override=empty_slot_override,
            inject_ref_tags=inject_ref_tags,
        )
