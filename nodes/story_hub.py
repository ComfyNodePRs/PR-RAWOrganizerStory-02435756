"""NOD-01: ROS_StoryHub — Unified Project selector, Story Raw Manager launcher,
Story sequence mode (story_mode + story_count), CLIP pass-through, and @/+/ / prompt resolver.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, Dict, List, Tuple

try:
    from ..core.clip_registry import register_active_clip
    from ..core.image_utils import build_normalized_batch, load_image_pil
    from ..core.resolver import resolve_story_prompt
except ImportError:
    from core.clip_registry import register_active_clip
    from core.image_utils import build_normalized_batch, load_image_pil
    from core.resolver import resolve_story_prompt
from .paths import get_storage

STORY_MODE_OFF = "off"
STORY_MODE_BY_COUNT = "by_count"


def _list_project_choices() -> List[str]:
    storage = get_storage()
    projects = storage.list_projects()
    if not projects:
        created = storage.create_project(
            name="Default Story",
            description="Initial project created automatically.",
            slug="default_story",
        )
        return [created["folder_id"]]
    return [p["folder_id"] for p in projects]


def _list_story_mode_choices() -> List[str]:
    """Build story_mode dropdown: 'off' (default), 'by_count', plus every KFR Story item."""
    storage = get_storage()
    choices: List[str] = [STORY_MODE_OFF, STORY_MODE_BY_COUNT]
    seen: set[str] = {STORY_MODE_OFF, STORY_MODE_BY_COUNT}
    for prj in storage.list_projects():
        try:
            items = storage.list_elements(prj["folder_id"], category="KFR")
        except Exception:
            continue
        for item in items:
            label = f"{item['code']} | {item['alias']} — {item['name']}"
            if label not in seen:
                seen.add(label)
                choices.append(label)
    return choices


def _project_fingerprint(project_id: str) -> str:
    """Compute a fast modification-time digest over project.json and all element JSONs."""
    storage = get_storage()
    try:
        pdir = storage.get_project_dir(project_id)
    except FileNotFoundError:
        return "missing"

    h = hashlib.sha256()
    pj = pdir / "project.json"
    if pj.is_file():
        st = pj.stat()
        h.update(f"project.json:{st.st_mtime_ns}:{st.st_size}".encode("utf-8"))

    el_root = pdir / "elements"
    if el_root.is_dir():
        for fp in sorted(el_root.rglob("*.json")):
            try:
                st = fp.stat()
                h.update(f"{fp.relative_to(pdir).as_posix()}:{st.st_mtime_ns}:{st.st_size}".encode("utf-8"))
            except OSError:
                continue
    return h.hexdigest()[:16]


class ROS_StoryHub:
    """NOD-01: Unified Story Raw hub with Story sequence mode (story_mode + story_count),
    nested @/+ resolution, CLIP pass-through, and clean 5-pin outputs.
    """

    CATEGORY = "RawOrganizerStory"
    FUNCTION = "run"
    RETURN_TYPES = ("ROS_BUNDLE", "IMAGE", "STRING", "STRING", "CLIP")
    RETURN_NAMES = ("story_bundle", "preview_batch", "expanded_text", "diagnostics", "clip")

    @classmethod
    def INPUT_TYPES(cls) -> Dict[str, Any]:
        choices = _list_project_choices()
        story_choices = _list_story_mode_choices()
        return {
            "required": {
                "project_id": (choices, {"default": choices[0]}),
                "prompt": (
                    "STRING",
                    {
                        "multiline": True,
                        "default": "@aria walks slowly through @callejon_lluvia holding @reloj_laton +plano_medio_35mm +dolly_lateral +neon_contraluz +hibrido_pictorico +noir_35mm",
                        "placeholder": "Use @ for entities, + for direction/style, or '/' for the quick Radial Dial...",
                    },
                ),
                "max_refs": ("INT", {"default": 9, "min": 1, "max": 9, "step": 1}),
                "refs_per_element": ("INT", {"default": 1, "min": 1, "max": 3, "step": 1}),
            },
            "optional": {
                "clip": ("CLIP",),
                "extra_audio_notes": (
                    "STRING",
                    {
                        "multiline": False,
                        "default": "",
                        "placeholder": "Optional ambient/soundscape notes for the scene...",
                    },
                ),
                "story_mode": (story_choices, {"default": STORY_MODE_OFF}),
                "story_count": ("INT", {"default": 1, "min": 1, "max": 999, "step": 1}),
            },
        }

    @classmethod
    def VALIDATE_INPUTS(cls, project_id: str, story_mode: str = STORY_MODE_OFF):
        """Allow newly created projects and Story (KFR) items from UI-02 without restarting ComfyUI."""
        try:
            get_storage().get_project_dir(project_id)
            return True
        except FileNotFoundError:
            return f"Project not found: '{project_id}'. Create or select it in Story Raw Manager (UI-02)."

    @classmethod
    def IS_CHANGED(
        cls,
        project_id: str,
        prompt: str,
        max_refs: int,
        refs_per_element: int,
        clip: Any = None,
        extra_audio_notes: str = "",
        story_mode: str = STORY_MODE_OFF,
        story_count: int = 1,
    ) -> str:
        fp = _project_fingerprint(project_id)
        clip_id = id(clip) if clip is not None else 0
        raw = (
            f"{project_id}|{fp}|{prompt}|{max_refs}|{refs_per_element}|"
            f"{clip_id}|{extra_audio_notes}|{story_mode}|{story_count}"
        )
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def run(
        self,
        project_id: str,
        prompt: str,
        max_refs: int = 9,
        refs_per_element: int = 1,
        clip: Any = None,
        extra_audio_notes: str = "",
        story_mode: str = STORY_MODE_OFF,
        story_count: int = 1,
    ) -> Tuple[Dict[str, Any], Any, str, str, Any]:
        if clip is not None:
            register_active_clip(clip)

        storage = get_storage()
        bundle = resolve_story_prompt(
            storage=storage,
            project_id=project_id,
            prompt=prompt,
            max_refs=max_refs,
            refs_per_element=refs_per_element,
            extra_audio_notes=extra_audio_notes,
            story_mode=story_mode,
            story_count=story_count,
        )

        # Optional lightweight visual preview batch (firstframe & lastframe come first when Story mode active)
        preview_batch = None
        ref_entries = bundle.get("references") or []
        if ref_entries:
            pil_images = []
            for ref in ref_entries[:max_refs]:
                abs_path = Path(ref["abs_path"])
                if abs_path.is_file():
                    try:
                        pil_images.append(load_image_pil(abs_path))
                    except Exception:
                        continue
            if pil_images:
                try:
                    preview_batch = build_normalized_batch(
                        pil_images,
                        strategy="pad_uniform",
                        width=512,
                        height=512,
                        multiple_of=8,
                    )
                except RuntimeError:
                    preview_batch = None

        diagnostics_text = "\n".join(bundle.get("diagnostics") or []) or "OK"
        return (
            bundle,
            preview_batch,
            bundle.get("expanded_text", ""),
            diagnostics_text,
            clip,
        )
