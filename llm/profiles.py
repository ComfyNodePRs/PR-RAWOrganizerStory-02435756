"""Dual-treatment model profile loader & deterministic slot planner (LLM-02).

Each profile JSON defines:
  - text_treatment: how the local LLM (or deterministic template) compiles text.
  - image_treatment: how reference images are ordered, capped, tagged, and resized.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_SAFE_PROFILE_ID_RE = re.compile(r"[^a-z0-9_-]+")

try:
    from ..core.taxonomy import CATEGORY_IDS
except ImportError:
    from core.taxonomy import CATEGORY_IDS

VALID_CONFLICT_RESOLUTIONS: Tuple[str, ...] = ("rank_override", "none")

DEFAULT_TEXT_TREATMENT: Dict[str, Any] = {
    "output_language": "en",
    "format": "natural_language",
    "supports_negative": True,
    "supports_audio": False,
    "conflict_resolution": "rank_override",
    "reference_tag_template": "",
    "required_sections": [],
    "system_prompt": "Adapt the Story Bible prompt cleanly for visual generation. Return JSON with 'positive' and 'negative'.",
}

CATEGORY_ROLE_SCOPE: Dict[str, str] = {
    "CHR": "subject/identity/wardrobe",
    "ENV": "setting/architecture/atmosphere",
    "OBJ": "prop/object",
    "KFR": "keyframe/story_beat",
    "EXP": "facial_expression/emotion",
    "LIT": "lighting/color_temperature",
    "ANM": "animation_cadence/motion_style",
    "MOV": "camera_movement/action",
    "FRM": "framing/lens/composition",
    "STY": "palette/medium/art_style",
}

DOMAIN_AUTHORITY_MAP: Tuple[Tuple[str, str], ...] = (
    ("visual_style", "STY"),
    ("framing_composition", "FRM"),
    ("lighting_atmosphere", "LIT"),
    ("camera_motion", "MOV"),
    ("animation_style", "ANM"),
    ("facial_expression", "EXP"),
)

REFACTOR_DIRECTIVE = (
    "CRITICAL PROMPT REFACTORING RULE (ANTI-CONCATENATION):\n"
    "- NEVER concatenate, list, or paste the input element descriptions one after another "
    "(FORBIDDEN: 'Name: description. Modifier 1. Modifier 2.').\n"
    "- SYNTHESIZE and REWRITE from scratch into ONE unified, cohesive, refactored prompt engineered "
    "natively for the target model's format, idioms, and output language (`target_output_contract`).\n"
    "- Translate any Spanish or mixed-language notes into natural target-language phrasing, weave entity "
    "traits organically into the scene action, strip all @alias/+alias/[CODE] markers, and actively prune "
    "contradicting words from subordinate elements."
)

RANK_OVERRIDE_RULES = (
    "Hierarchy, Domain Authority & Conflict Resolution Rules (`domain_authorities` + `priority_hierarchy`):\n"
    "1. Dedicated Domain Authority (`domain_authorities` — ALWAYS overrides incidental traits inside @CHR/@ENV/@OBJ/@KFR REGARDLESS of position in the prompt):\n"
    "   - Visual Style (+STY): Whenever ANY +STY element is present, it holds supreme authority over art style, medium, rendering finish, and global aesthetic palette. ALWAYS omit conflicting style, render, or medium cues embedded inside @CHR/@ENV/@OBJ/@KFR (even when those entities appear earlier in the prompt). If multiple +STY exist, the higher-rank one governs.\n"
    "   - Framing & Composition (+FRM): Whenever ANY +FRM element is present, it holds supreme authority over shot type, framing, camera angle, focal length, and spatial composition. ALWAYS omit conflicting composition, shot-size, or lens cues embedded inside @CHR/@ENV/@OBJ/@KFR (even when those entities appear earlier). If multiple +FRM exist, the higher-rank one governs.\n"
    "   - Lighting (+LIT), Camera Motion (+MOV), Animation (+ANM), Expression (+EXP): Whenever present, each dedicated '+' modifier governs its domain over incidental lighting, camera-move, animation, or expression cues inside @CHR/@ENV/@OBJ/@KFR.\n"
    "2. Prominence, Detail Budget & Tie-Breaking (`priority_hierarchy` — ordered from rank 1 downward):\n"
    "   - Give the richest descriptive detail to ranks 1..2 (`prominence: primary`); compress subordinate elements (`secondary`) into concise supporting clauses (silhouette, structure, or brief context).\n"
    "   - Color / Palette Suppression: When a higher-rank element or active +STY/+LIT defines a specific palette (e.g., monochrome, ink, sepia, neon), keep ONLY shape, wardrobe, materials, and texture from subordinate @CHR/@ENV/@OBJ and drop their conflicting original colors.\n"
    "   - Same-Domain Ties: When two elements compete within the same domain, the lower-numbered rank wins.\n"
    "3. Reference Slot Alignment: Keep emphasis and any retention markers (e.g., `[retention_analysis]` in MiniMax H3) aligned with `domain_authorities`, `priority_hierarchy`, and `assigned_reference_slots` (for example, when +STY governs style, instruct character slots to supply identity/silhouette without overriding the style slot's medium or palette)."
)

VALID_SLOT_ORDER_MODES: Tuple[str, ...] = ("prompt_order", "category_priority")

DEFAULT_IMAGE_TREATMENT: Dict[str, Any] = {
    "max_slots": 9,
    "slot_order_mode": "prompt_order",
    "priority_order": list(CATEGORY_IDS),
    "refs_per_element_default": 1,
    "slot_resize_strategy": "native",
    "slot_max_edge": 0,
    "slot_multiple_of": 1,
    "batch_strategy": "pad_uniform",
    "batch_width": 1024,
    "batch_height": 1024,
    "empty_slot_policy": "none",
    "binding_instructions": "Reference {index} for {name} ({category}, {role}): {caption}",
}


def normalize_profile(raw: Dict[str, Any], fallback_id: str) -> Dict[str, Any]:
    """Validate and fill defaults for a dual-treatment profile JSON."""
    text_t = dict(DEFAULT_TEXT_TREATMENT)
    if isinstance(raw.get("text_treatment"), dict):
        text_t.update(raw["text_treatment"])

    conflict_res = str(text_t.get("conflict_resolution") or "rank_override").strip().lower()
    text_t["conflict_resolution"] = (
        conflict_res if conflict_res in VALID_CONFLICT_RESOLUTIONS else "rank_override"
    )

    img_t = dict(DEFAULT_IMAGE_TREATMENT)
    if isinstance(raw.get("image_treatment"), dict):
        img_t.update(raw["image_treatment"])

    order_mode = str(img_t.get("slot_order_mode") or "prompt_order").strip().lower()
    img_t["slot_order_mode"] = order_mode if order_mode in VALID_SLOT_ORDER_MODES else "prompt_order"
    img_t["max_slots"] = max(1, min(9, int(img_t.get("max_slots", 9))))
    img_t["slot_max_edge"] = max(0, int(img_t.get("slot_max_edge", 0)))
    img_t["slot_multiple_of"] = max(1, int(img_t.get("slot_multiple_of", 1)))
    img_t["batch_width"] = max(64, int(img_t.get("batch_width", 1024)))
    img_t["batch_height"] = max(64, int(img_t.get("batch_height", 1024)))

    pid = str(raw.get("profile_id") or fallback_id).strip()
    return {
        "schema_version": str(raw.get("schema_version") or "1.0"),
        "profile_id": pid,
        "display_name": str(raw.get("display_name") or pid).strip(),
        "description": str(raw.get("description") or "").strip(),
        "text_treatment": text_t,
        "image_treatment": img_t,
    }


class ProfileRegistry:
    """Loads dual-treatment profile JSON files from profiles/*.json."""

    def __init__(self, profiles_dir: str | Path):
        self.profiles_dir = Path(profiles_dir).resolve()

    def list_profile_ids(self) -> List[str]:
        if not self.profiles_dir.is_dir():
            return ["minimax_h3_r2v", "generic"]
        ids = sorted(p.stem for p in self.profiles_dir.glob("*.json"))
        # Place flagship minimax_h3_r2v first for immediate UX convenience
        if "minimax_h3_r2v" in ids:
            ids.remove("minimax_h3_r2v")
            ids.insert(0, "minimax_h3_r2v")
        return ids or ["generic"]

    def list_profiles(self) -> List[Dict[str, Any]]:
        profiles: List[Dict[str, Any]] = []
        for pid in self.list_profile_ids():
            try:
                profiles.append(self.get_profile(pid))
            except Exception:
                continue
        return profiles

    def get_profile(self, profile_id: str) -> Dict[str, Any]:
        safe_id = Path(str(profile_id or "generic")).stem
        fp = (self.profiles_dir / f"{safe_id}.json").resolve()
        try:
            fp.relative_to(self.profiles_dir)
        except ValueError as exc:
            raise ValueError(f"Invalid profile_id: {profile_id}") from exc

        if not fp.is_file():
            raise FileNotFoundError(f"Profile '{safe_id}' not found in {self.profiles_dir}")

        with fp.open("r", encoding="utf-8") as fh:
            raw = json.load(fh)
        return normalize_profile(raw, fallback_id=safe_id)

    @staticmethod
    def sanitize_profile_id(profile_id: str) -> str:
        cleaned = _SAFE_PROFILE_ID_RE.sub("_", str(profile_id or "").strip().lower()).strip("_-")
        if not cleaned:
            raise ValueError("profile_id must contain alphanumeric characters (a-z, 0-9, _, -).")
        return cleaned[:64]

    def save_profile(self, data: Dict[str, Any], profile_id: Optional[str] = None) -> Dict[str, Any]:
        """Create or update a dual-treatment profile JSON atomically (LLM-04)."""
        raw_id = profile_id or str(data.get("profile_id") or data.get("display_name") or "")
        safe_id = self.sanitize_profile_id(raw_id)
        payload = dict(data)
        payload["profile_id"] = safe_id
        normalized = normalize_profile(payload, fallback_id=safe_id)

        self.profiles_dir.mkdir(parents=True, exist_ok=True)
        fp = (self.profiles_dir / f"{safe_id}.json").resolve()
        try:
            fp.relative_to(self.profiles_dir)
        except ValueError as exc:
            raise ValueError(f"Unsafe profile path: {safe_id}") from exc

        tmp = fp.with_suffix(".json.tmp")
        with tmp.open("w", encoding="utf-8") as fh:
            json.dump(normalized, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        os.replace(tmp, fp)
        return normalized

    def delete_profile(self, profile_id: str) -> bool:
        """Delete a profile JSON while preventing deletion of the last remaining profile."""
        safe_id = self.sanitize_profile_id(profile_id)
        existing_ids = self.list_profile_ids()
        if safe_id not in existing_ids:
            return False
        if len(existing_ids) <= 1:
            raise ValueError("Cannot delete the last remaining profile.")
        fp = (self.profiles_dir / f"{safe_id}.json").resolve()
        fp.relative_to(self.profiles_dir)
        if fp.is_file():
            fp.unlink()
            return True
        return False

    def import_profile(
        self,
        payload: Dict[str, Any] | List[Dict[str, Any]],
        collision_policy: str = "rename",
    ) -> Dict[str, Any]:
        """Import one or more profile JSON dicts with 'rename' or 'overwrite' collision policy."""
        policy = (collision_policy or "rename").strip().lower()
        if policy not in ("rename", "overwrite"):
            raise ValueError(f"Unsupported collision_policy: {collision_policy}")

        items = payload if isinstance(payload, list) else [payload]
        imported_ids: List[str] = []
        renamed_map: Dict[str, str] = {}

        for item in items:
            if not isinstance(item, dict):
                continue
            base_id = self.sanitize_profile_id(str(item.get("profile_id") or item.get("display_name") or "custom_profile"))
            target_id = base_id
            existing = set(self.list_profile_ids())
            if target_id in existing and policy == "rename":
                suffix = 2
                while f"{base_id}_{suffix}" in existing:
                    suffix += 1
                target_id = f"{base_id}_{suffix}"
                renamed_map[base_id] = target_id

            saved = self.save_profile(item, profile_id=target_id)
            imported_ids.append(saved["profile_id"])

        return {
            "imported_count": len(imported_ids),
            "imported_ids": imported_ids,
            "renamed": renamed_map,
        }


def plan_image_slots(story_bundle: Dict[str, Any], profile: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Assign deterministic 1-based slots (1..max_slots) according to profile.image_treatment."""
    img_t = profile["image_treatment"]
    text_t = profile["text_treatment"]

    priority_list: List[str] = list(img_t.get("priority_order") or CATEGORY_IDS)
    priority_rank = {cat: i for i, cat in enumerate(priority_list)}

    bundle_max = int(story_bundle.get("max_refs", 9))
    profile_max = int(img_t.get("max_slots", 9))
    max_slots = max(1, min(9, bundle_max, profile_max))

    candidates = list(story_bundle.get("references") or [])
    # Pin active Story firstframe (1) and lastframe (2) strictly first in batch/slots.
    # Otherwise sort either by prompt appearance order (depth=0 before nested depth>0)
    # or by profile category priority when slot_order_mode == "category_priority".
    order_mode = str(img_t.get("slot_order_mode") or "prompt_order").strip().lower()
    if order_mode not in VALID_SLOT_ORDER_MODES:
        order_mode = "prompt_order"
    indexed_candidates = list(enumerate(candidates))

    def _slot_sort_key(pair: Tuple[int, Dict[str, Any]]) -> Tuple[int, int, int, int]:
        orig_idx, ref = pair
        pinned = int(ref.get("pinned_frame") or 0)
        if pinned > 0:
            return (0, pinned, 0, orig_idx)
        depth = int(ref.get("depth") or 0)
        if order_mode == "category_priority":
            return (1, priority_rank.get(ref.get("category", "STY"), 999), depth, orig_idx)
        return (1, depth, 0, orig_idx)

    indexed_candidates.sort(key=_slot_sort_key)

    tag_template = str(text_t.get("reference_tag_template") or "")
    binding_tpl = str(img_t.get("binding_instructions") or DEFAULT_IMAGE_TREATMENT["binding_instructions"])

    slot_plan: List[Dict[str, Any]] = []
    seen_paths: set[str] = set()

    for _, ref in indexed_candidates:
        if len(slot_plan) >= max_slots:
            break
        abs_path = str(ref.get("abs_path") or "")
        if not abs_path or abs_path in seen_paths:
            continue
        seen_paths.add(abs_path)

        slot_idx = len(slot_plan) + 1
        tag = tag_template.format(index=slot_idx) if tag_template else f"Ref {slot_idx}"
        caption = str(ref.get("caption") or "").strip() or f"{ref.get('role', 'general')} visual reference"

        try:
            binding_line = binding_tpl.format(
                index=slot_idx,
                tag=tag,
                name=ref.get("element_name", ref.get("element_code", "Element")),
                code=ref.get("element_code", ""),
                category=ref.get("category", ""),
                role=ref.get("role", "general"),
                caption=caption,
            )
        except Exception:
            binding_line = f"{tag} -> {ref.get('element_code', '')} ({ref.get('role', 'general')}): {caption}"

        slot_plan.append(
            {
                "slot": slot_idx,
                "tag": tag,
                "has_inline_tag": bool(tag_template),
                "element_code": ref.get("element_code", ""),
                "element_name": ref.get("element_name", ""),
                "category": ref.get("category", ""),
                "ref_id": ref.get("ref_id", ""),
                "role": ref.get("role", "general"),
                "weight": float(ref.get("weight", 1.0)),
                "caption": caption,
                "rel_path": ref.get("rel_path", ""),
                "abs_path": abs_path,
                "binding_line": binding_line,
            }
        )

    return slot_plan


def format_slot_map_text(slot_plan: List[Dict[str, Any]]) -> str:
    """Format a human-readable summary mapping tags to ref_image_N pins."""
    if not slot_plan:
        return "(No reference images assigned)"
    lines = []
    for item in slot_plan:
        lines.append(
            f"ref_image_{item['slot']} | {item['tag']} -> {item['element_code']} "
            f"({item['element_name']}, role={item['role']}, w={item['weight']})"
        )
    return "\n".join(lines)


def build_priority_hierarchy(
    story_bundle: Dict[str, Any],
    slot_plan: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """Build a unified, ranked element hierarchy combining entities & modifiers.

    Ordering key:
      1. depth (0 direct prompt mentions before nested depth > 0)
      2. -weight (explicit :weight boosts priority within the same depth)
      3. appearance order in the prompt (tie-breaker preserving prompt flow)
    """
    mention_pos: Dict[str, int] = {}
    for idx, m in enumerate(story_bundle.get("mentions") or []):
        tok = str(m.get("token") or "").strip().lower()
        if tok and tok not in mention_pos:
            mention_pos[tok] = idx

    slot_by_code: Dict[str, Dict[str, Any]] = {}
    for s in slot_plan or []:
        code = str(s.get("element_code") or "").upper()
        if code and code not in slot_by_code:
            slot_by_code[code] = s

    combined = list(story_bundle.get("entities") or []) + list(story_bundle.get("modifiers") or [])
    indexed: List[Tuple[Tuple[int, float, int], float, Dict[str, Any]]] = []
    for fallback_idx, el in enumerate(combined):
        depth = int(el.get("depth") or 0)
        try:
            weight = float(el.get("weight", 1.0))
        except (TypeError, ValueError):
            weight = 1.0

        if "order" in el and el["order"] is not None:
            app_order = int(el["order"])
        else:
            code_l = str(el.get("code") or "").lower()
            alias_l = str(el.get("alias") or "").lower()
            app_order = mention_pos.get(
                code_l,
                mention_pos.get(alias_l, len(mention_pos) + fallback_idx),
            )
        indexed.append(((depth, -round(weight, 4), app_order), weight, el))

    indexed.sort(key=lambda pair: pair[0])

    hierarchy: List[Dict[str, Any]] = []
    for rank, (_, safe_weight, el) in enumerate(indexed, start=1):
        code = str(el.get("code") or "")
        cat = str(el.get("category") or "")
        slot_info = slot_by_code.get(code.upper())
        entry: Dict[str, Any] = {
            "rank": rank,
            "code": code,
            "prefix": str(el.get("prefix") or "@"),
            "category": cat,
            "alias": str(el.get("alias") or ""),
            "name": str(el.get("name") or code),
            "description": str(el.get("description") or ""),
            "depth": int(el.get("depth") or 0),
            "weight": safe_weight,
            "role_scope": CATEGORY_ROLE_SCOPE.get(cat, "general"),
            "prominence": "primary" if rank <= 2 else "secondary",
        }
        if slot_info:
            entry["slot"] = slot_info["slot"]
            entry["slot_tag"] = slot_info["tag"]
        hierarchy.append(entry)

    return hierarchy


def build_domain_authorities(hierarchy: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Select the highest-rank dedicated '+' modifier governing each creative domain,
    regardless of where it appeared relative to @CHR/@ENV/@OBJ/@KFR in the prompt.
    """
    authorities: Dict[str, Dict[str, Any]] = {}
    for domain_key, cat_id in DOMAIN_AUTHORITY_MAP:
        for item in hierarchy:
            if item.get("category") == cat_id:
                auth: Dict[str, Any] = {
                    "code": item["code"],
                    "category": cat_id,
                    "name": item["name"],
                    "rank": item["rank"],
                    "weight": item["weight"],
                }
                if "slot" in item:
                    auth["slot"] = item["slot"]
                    auth["slot_tag"] = item["slot_tag"]
                authorities[domain_key] = auth
                break
    return authorities


def build_llm_messages(
    story_bundle: Dict[str, Any],
    profile: Dict[str, Any],
    slot_plan: List[Dict[str, Any]],
    custom_instructions: str = "",
    system_prompt_override: str = "",
) -> Tuple[str, str]:
    """Build (system_prompt, user_prompt) for the local LLM based on dual-treatment rules."""
    text_t = profile["text_treatment"]
    img_t = profile["image_treatment"]

    base_system = (
        system_prompt_override.strip()
        if isinstance(system_prompt_override, str) and system_prompt_override.strip()
        else str(text_t.get("system_prompt") or DEFAULT_TEXT_TREATMENT["system_prompt"]).strip()
    )
    system_parts = [base_system, f"\n{REFACTOR_DIRECTIVE}"]
    conflict_mode = str(text_t.get("conflict_resolution") or "rank_override").strip().lower()
    if conflict_mode == "rank_override":
        system_parts.append(f"\n{RANK_OVERRIDE_RULES}")
    if custom_instructions and custom_instructions.strip():
        system_parts.append(f"\nAdditional User Instructions:\n{custom_instructions.strip()}")
    system_prompt = "\n".join(system_parts)

    hierarchy = build_priority_hierarchy(story_bundle, slot_plan=slot_plan)
    domain_authorities = build_domain_authorities(hierarchy)
    rank_by_code = {h["code"]: h["rank"] for h in hierarchy}
    prominence_by_code = {h["code"]: h["prominence"] for h in hierarchy}

    sorted_entities = sorted(
        story_bundle.get("entities", []),
        key=lambda e: rank_by_code.get(e.get("code", ""), 9999),
    )
    sorted_modifiers = sorted(
        story_bundle.get("modifiers", []),
        key=lambda m: rank_by_code.get(m.get("code", ""), 9999),
    )

    payload_for_llm = {
        "target_model_profile": profile["profile_id"],
        "target_output_contract": {
            "profile_id": profile["profile_id"],
            "model_name": profile["display_name"],
            "output_language": text_t.get("output_language", "en"),
            "format": text_t.get("format", "natural_language"),
            "supports_negative": bool(text_t.get("supports_negative", True)),
            "supports_audio": bool(text_t.get("supports_audio", False)),
            "required_sections": list(text_t.get("required_sections") or []),
            "reference_tag_template": text_t.get("reference_tag_template", ""),
        },
        "scene_intent": story_bundle.get("clean_prompt", ""),
        "raw_prompt": story_bundle.get("raw_prompt", ""),
        "domain_authorities": domain_authorities,
        "priority_hierarchy": [
            {
                "rank": h["rank"],
                "prominence": h["prominence"],
                "code": h["code"],
                "prefix": h["prefix"],
                "category": h["category"],
                "name": h["name"],
                "role_scope": h["role_scope"],
                "weight": h["weight"],
                "depth": h["depth"],
                **({"slot": h["slot"], "slot_tag": h["slot_tag"]} if "slot" in h else {}),
            }
            for h in hierarchy
        ],
        "entities": [
            {
                "rank": rank_by_code.get(e["code"], 999),
                "prominence": prominence_by_code.get(e["code"], "secondary"),
                "code": e["code"],
                "category": e["category"],
                "name": e["name"],
                "description": e["description"],
                "weight": e["weight"],
            }
            for e in sorted_entities
        ],
        "direction_and_style_modifiers": [
            {
                "rank": rank_by_code.get(m["code"], 999),
                "prominence": prominence_by_code.get(m["code"], "secondary"),
                "code": m["code"],
                "category": m["category"],
                "name": m["name"],
                "description": m["description"],
                "weight": m["weight"],
            }
            for m in sorted_modifiers
        ],
        "assigned_reference_slots": [
            {
                "slot": s["slot"],
                "tag": s["tag"],
                "element_code": s["element_code"],
                "element_name": s["element_name"],
                "category": s["category"],
                "role": s["role"],
                "binding_rule": s["binding_line"],
            }
            for s in slot_plan
        ],
        "image_treatment_summary": {
            "max_slots": img_t["max_slots"],
            "slot_order_mode": img_t.get("slot_order_mode", "prompt_order"),
            "reference_tag_template": text_t.get("reference_tag_template", ""),
        },
        "avoid_hints": story_bundle.get("avoid_list", []),
        "audio_notes": story_bundle.get("audio_notes", []) if text_t.get("supports_audio") else [],
    }

    target_lang = str(text_t.get("output_language") or "en")
    target_fmt = str(text_t.get("format") or "natural_language")
    req_sections = list(text_t.get("required_sections") or [])
    sec_hint = f" Required sections in order: {', '.join(req_sections)}." if req_sections else ""
    neg_hint = (
        'Put negative/avoid exclusions in "negative".'
        if text_t.get("supports_negative", True)
        else 'Keep "negative" as an empty string "".'
    )

    user_prompt = (
        f"REINTERPRET AND REWRITE (do NOT concatenate) the Story Bible context below into a brand-new, "
        f"refactored prompt engineered specifically for '{profile['display_name']}' "
        f"(output language: {target_lang}, format: {target_fmt}).{sec_hint}\n"
        "FORBIDDEN: Do NOT copy/paste element descriptions one after another, do NOT output bullet lists or "
        "'Name: description' concatenation, and do NOT leave any @alias, +alias, or [CODE] markers.\n"
        "REQUIRED: Fuse all entities, dedicated domain_authorities (+STY, +FRM, +LIT, +MOV, +ANM, +EXP), "
        "priority_hierarchy, and assigned_reference_slots into one cohesive, target-native prompt, actively "
        "omitting any attribute that contradicts a dedicated domain authority or higher-rank element.\n"
        f'Respond ONLY with a valid JSON object containing keys "positive" and "negative". {neg_hint}\n\n'
        + json.dumps(payload_for_llm, indent=2, ensure_ascii=False)
    )
    return system_prompt, user_prompt
