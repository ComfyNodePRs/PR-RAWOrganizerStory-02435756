"""Story prompt resolver assembling a model-agnostic ROS_STORY_BUNDLE (SYN-02, SYN-03, NOD-01-STR).

Architectural invariants:
  - Does NOT resize or distort reference images.
  - Does NOT hardcode model-specific tags like '<Picture 1>'.
  - Supports Story sequence mode (`story_mode` = 'off' | 'by_count' | specific KFR element)
    which ignores manual prompt, centers on the Story element's description, and pins its
    `firstframe` and `lastframe` at the front of the reference order (slots 1 & 2 / batch[0..1]).
  - Supports recursive nested `@` and `+` references inside any element's description (SYN-03)
    with cycle protection (`visited` set + `max_depth=3`).
"""

from __future__ import annotations

from collections import deque
from typing import Any, Dict, List, Optional

from .parser import PromptMention, parse_prompt_mentions
from .storage import StoryStorage
from .taxonomy import FIRST_FRAME_ROLES, LAST_FRAME_ROLES


def _build_clean_prompt(raw_prompt: str, replacements: List[tuple[int, int, str]]) -> str:
    """Replace @/+ tokens in raw_prompt with human-readable names/markers."""
    if not replacements:
        return raw_prompt.strip()
    parts: List[str] = []
    cursor = 0
    for start, end, text in sorted(replacements, key=lambda r: r[0]):
        parts.append(raw_prompt[cursor:start])
        parts.append(text)
        cursor = end
    parts.append(raw_prompt[cursor:])
    return " ".join("".join(parts).split())


def _extract_story_code(selection: str) -> str:
    """Extract 'KFR-001' from either 'KFR-001' or a dropdown label like 'KFR-001 | escena_01 — ...'."""
    if not selection:
        return ""
    s = str(selection).strip()
    if not s or s.lower() in ("off", "(none)", "none", "by_count"):
        return ""
    return s.split("|", 1)[0].strip().upper()


def _select_story_element(
    storage: StoryStorage,
    project_id: str,
    story_mode: str,
    story_count: int,
) -> tuple[Optional[Dict[str, Any]], Optional[str]]:
    """Resolve the active Story (KFR) element when story_mode != 'off'."""
    mode = (story_mode or "off").strip()
    mode_low = mode.lower()
    if mode_low in ("", "off", "(none)", "none"):
        return None, None

    if mode_low == "by_count":
        idx = max(1, int(story_count))
        kfr_list = storage.list_elements(project_id, category="KFR")
        if not kfr_list:
            return None, "Story mode (by_count) is active, but the project has no Story/Frames (KFR) elements."
        # Prefer exact code match KFR-{idx:03d} if present; otherwise 1-based list index
        expected_code = f"KFR-{idx:03d}"
        for item in kfr_list:
            if item["code"] == expected_code:
                return item, None
        if idx <= len(kfr_list):
            return kfr_list[idx - 1], None
        return None, f"story_count={idx} out of range (the project has {len(kfr_list)} Story/Frames element(s))."

    token = _extract_story_code(mode)
    if not token:
        return None, f"Invalid Story selection: '{story_mode}'"
    el, _ = storage.find_element(project_id, token)
    if el is None:
        return None, f"Story element not found: '{token}'"
    return el, None


def resolve_story_prompt(
    storage: StoryStorage,
    project_id: str,
    prompt: str,
    max_refs: int = 9,
    refs_per_element: int = 1,
    extra_audio_notes: str = "",
    story_mode: str = "off",
    story_count: int = 1,
    active_frame: str = "",
    max_recursion_depth: int = 3,
) -> Dict[str, Any]:
    """Resolve prompt (or active Story element) and nested @/+ mentions into a ROS_STORY_BUNDLE."""
    project = storage.get_project(project_id)

    # Backwards compatibility: if caller passed legacy active_frame while story_mode is off
    effective_mode = story_mode
    if (not effective_mode or effective_mode.lower() == "off") and active_frame and active_frame.lower() not in ("(none)", "none", "off"):
        effective_mode = active_frame

    diagnostics: List[str] = []
    story_el, story_err = _select_story_element(storage, project_id, effective_mode, story_count)
    if story_err:
        diagnostics.append(story_err)

    entities: List[Dict[str, Any]] = []
    modifiers: List[Dict[str, Any]] = []
    seen_codes: set[str] = set()
    candidate_refs: List[Dict[str, Any]] = []
    avoid_list: List[str] = []
    audio_notes: List[str] = []

    max_refs_clamped = max(1, min(9, int(max_refs)))
    refs_per_el_clamped = max(1, min(5, int(refs_per_element)))

    active_story_info: Optional[Dict[str, Any]] = None

    # When Story mode is active, ignore manual prompt and center on the Story element's description + firstframe/lastframe
    if story_el is not None:
        effective_prompt = str(story_el.get("description") or "").strip()
        seen_codes.add(story_el["code"])

        first_ref_entry = None
        last_ref_entry = None
        extra_story_refs = []
        for ref in story_el.get("references", []):
            role = ref.get("role", "")
            if role in FIRST_FRAME_ROLES and first_ref_entry is None:
                first_ref_entry = ref
            elif role in LAST_FRAME_ROLES and last_ref_entry is None:
                last_ref_entry = ref
            else:
                extra_story_refs.append(ref)

        ordered_story_refs: List[tuple[int, Dict[str, Any], str]] = []
        if first_ref_entry is not None:
            ordered_story_refs.append((1, first_ref_entry, "firstframe"))
        if last_ref_entry is not None:
            ordered_story_refs.append((2, last_ref_entry, "lastframe"))
        for extra_r in extra_story_refs:
            ordered_story_refs.append((0, extra_r, extra_r.get("role", "general")))

        first_abs = ""
        last_abs = ""
        for pin_order, ref, norm_role in ordered_story_refs:
            rel_path = ref.get("path", "")
            if not rel_path:
                continue
            try:
                abs_path = storage.resolve_asset_path(project_id, rel_path)
            except ValueError as exc:
                diagnostics.append(f"Invalid path in {story_el['code']}: {exc}")
                continue
            if not abs_path.is_file():
                diagnostics.append(f"Missing image for {story_el['code']} ({norm_role}): {rel_path}")
                continue
            if pin_order == 1:
                first_abs = str(abs_path)
            elif pin_order == 2:
                last_abs = str(abs_path)

            candidate_refs.append(
                {
                    "element_code": story_el["code"],
                    "element_name": story_el["name"],
                    "category": story_el["category"],
                    "prefix": story_el["prefix"],
                    "ref_id": ref.get("id", norm_role),
                    "role": norm_role,
                    "weight": round(float(ref.get("weight", 1.0)), 3),
                    "caption": ref.get("caption", "") or norm_role,
                    "rel_path": rel_path,
                    "abs_path": str(abs_path),
                    "pinned_frame": pin_order,  # 1=firstframe, 2=lastframe -> strictly first in batch/slots
                    "depth": 0,
                }
            )

        active_story_info = {
            "code": story_el["code"],
            "alias": story_el["alias"],
            "name": story_el["name"],
            "description": effective_prompt,
            "story_mode": effective_mode,
            "story_count": int(story_count),
            "firstframe_path": first_abs,
            "lastframe_path": last_abs,
        }
        if story_el.get("avoid"):
            avoid_list.append(story_el["avoid"])
        if story_el.get("audio_notes"):
            audio_notes.append(story_el["audio_notes"])
    else:
        effective_prompt = prompt or ""

    # ------------------------------------------------------------------
    # Recursive @/+ resolution engine (SYN-03) with cycle protection
    # ------------------------------------------------------------------
    root_mentions: List[PromptMention] = parse_prompt_mentions(effective_prompt)
    root_replacements: List[tuple[int, int, str]] = []

    def _collect_element_refs(el: Dict[str, Any], weight_mult: float, depth: int = 0) -> None:
        taken = 0
        for ref in el.get("references", []):
            if taken >= refs_per_el_clamped:
                break
            rel_path = ref.get("path", "")
            if not rel_path:
                continue
            try:
                abs_path = storage.resolve_asset_path(project_id, rel_path)
            except ValueError as exc:
                diagnostics.append(f"Invalid path in {el['code']}: {exc}")
                continue
            if not abs_path.is_file():
                diagnostics.append(
                    f"Missing image for {el['code']} ({ref.get('id', 'ref')}): {rel_path}"
                )
                continue
            candidate_refs.append(
                {
                    "element_code": el["code"],
                    "element_name": el["name"],
                    "category": el["category"],
                    "prefix": el["prefix"],
                    "ref_id": ref.get("id", f"ref_{taken + 1:02d}"),
                    "role": ref.get("role", "general"),
                    "weight": round(float(ref.get("weight", 1.0)) * weight_mult, 3),
                    "caption": ref.get("caption", ""),
                    "rel_path": rel_path,
                    "abs_path": str(abs_path),
                    "pinned_frame": 0,
                    "depth": int(depth),
                }
            )
            taken += 1

    # Breadth-first resolution ensures direct prompt mentions (depth=0) are always
    # collected in exact prompt order before nested references (depth>0).
    queue: deque[tuple[List[PromptMention], int, bool, str]] = deque(
        [(root_mentions, 0, True, "")]
    )
    while queue:
        mentions, depth, collect_replacements, parent_code = queue.popleft()
        if depth > max_recursion_depth:
            continue
        for mention in mentions:
            el, prefix_mismatch = storage.find_element(
                project_id,
                mention.token,
                expected_prefix=mention.prefix,
            )
            if el is None:
                where = f" (in {parent_code})" if parent_code else ""
                diagnostics.append(f"Element not found{where}: {mention.prefix}{mention.token}")
                continue

            if prefix_mismatch:
                diagnostics.append(
                    f"Cross-prefix in '{mention.raw}': {el['code']} ({el['name']}) "
                    f"belongs to '{el['prefix']}' (category {el['category']}). Resolved anyway."
                )

            if collect_replacements:
                if el["prefix"] == "@":
                    root_replacements.append((mention.start, mention.end, f"{el['name']} [{el['code']}]"))
                else:
                    root_replacements.append((mention.start, mention.end, ""))

            if el["code"] in seen_codes:
                continue
            seen_codes.add(el["code"])

            entry = {
                "code": el["code"],
                "category": el["category"],
                "prefix": el["prefix"],
                "alias": el["alias"],
                "name": el["name"],
                "description": el["description"],
                "avoid": el.get("avoid", ""),
                "audio_notes": el.get("audio_notes", ""),
                "tags": el.get("tags", []),
                "weight": mention.weight,
                "reference_count": len(el.get("references", [])),
                "depth": depth,
                "order": len(entities) + len(modifiers),
            }

            if el["prefix"] == "@":
                entities.append(entry)
            else:
                modifiers.append(entry)

            if entry["avoid"]:
                avoid_list.append(entry["avoid"])
            if entry["audio_notes"]:
                audio_notes.append(entry["audio_notes"])

            _collect_element_refs(el, mention.weight, depth=depth)

            # SYN-03: enqueue nested @/+ references inside this element's description
            nested_desc = el.get("description") or ""
            if depth + 1 <= max_recursion_depth and nested_desc and ("@" in nested_desc or "+" in nested_desc):
                nested_mentions = parse_prompt_mentions(nested_desc)
                if nested_mentions:
                    queue.append((nested_mentions, depth + 1, False, el["code"]))

    if extra_audio_notes and extra_audio_notes.strip():
        audio_notes.append(extra_audio_notes.strip())

    avoid_list = list(dict.fromkeys(avoid_list))
    audio_notes = list(dict.fromkeys(audio_notes))
    clean_prompt = _build_clean_prompt(effective_prompt, root_replacements)

    # Human-readable model-agnostic expanded summary
    lines: List[str] = []
    if active_story_info:
        lines.append(
            f"[Active Story: {active_story_info['code']} ({active_story_info['name']})]"
        )
    if clean_prompt:
        lines.append(f"Scene: {clean_prompt}")
    if entities:
        lines.append("\n[Entities @]")
        for e in entities:
            w = f" (weight {e['weight']})" if e["weight"] != 1.0 else ""
            lines.append(f"- {e['code']} ({e['name']}){w}: {e['description']}")
    if modifiers:
        lines.append("\n[Direction & Style +]")
        for m in modifiers:
            w = f" (weight {m['weight']})" if m["weight"] != 1.0 else ""
            lines.append(f"- {m['code']} ({m['name']}){w}: {m['description']}")
    if audio_notes:
        lines.append("\n[Audio Notes]")
        lines.append("- " + "; ".join(audio_notes))
    if avoid_list:
        lines.append("\n[Avoid]")
        lines.append("- " + "; ".join(avoid_list))

    expanded_text = "\n".join(lines).strip()

    return {
        "schema_version": "1.0",
        "bundle_type": "ROS_STORY_BUNDLE",
        "project": {
            "folder_id": project["folder_id"],
            "code": project["code"],
            "name": project["name"],
            "description": project["description"],
            "project_dir": project["project_dir"],
        },
        "raw_prompt": effective_prompt,
        "manual_prompt_ignored": bool(story_el is not None),
        "clean_prompt": clean_prompt,
        "expanded_text": expanded_text,
        "mentions": [m.to_dict() for m in root_mentions],
        "entities": entities,
        "modifiers": modifiers,
        "references": candidate_refs,
        "active_story": active_story_info,
        "active_frame": active_story_info,  # backwards-compat alias
        "avoid_list": avoid_list,
        "audio_notes": audio_notes,
        "max_refs": max_refs_clamped,
        "refs_per_element": refs_per_el_clamped,
        "diagnostics": diagnostics,
    }
