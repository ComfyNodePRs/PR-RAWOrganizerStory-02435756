"""Project and pure atomic JSON element storage engine (DAT-01 to DAT-04).

Guarantees:
  - 100% model-agnostic project.json (DAT-02) and <CODE>.json (DAT-03) schemas.
  - Atomic JSON writes to prevent file corruption.
  - Strict path-traversal protection for all asset operations.
"""

from __future__ import annotations

import json
import os
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .image_utils import generate_thumbnail
from .taxonomy import (
    CATEGORY_IDS,
    FIRST_FRAME_ROLES,
    LAST_FRAME_ROLES,
    format_code,
    format_project_code,
    parse_code,
    parse_project_code,
    prefix_for_category,
    sanitize_alias,
    slugify,
    validate_category,
    validate_role,
)

SCHEMA_VERSION = "1.0"
_SAFE_FILENAME_RE = re.compile(r"[^a-zA-Z0-9._-]+")


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _atomic_write_json(path: Path, data: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    with tmp_path.open("w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    os.replace(tmp_path, path)


def _read_json(path: Path) -> Dict[str, Any]:
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def _safe_filename(filename: str, fallback: str = "reference.png") -> str:
    base = Path(filename or fallback).name
    cleaned = _SAFE_FILENAME_RE.sub("_", base).strip("._")
    if not cleaned:
        return fallback
    if "." not in cleaned:
        cleaned += ".png"
    return cleaned[:96]


def normalize_project_schema(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize project.json keeping strictly model-agnostic fields (DAT-02)."""
    counters_in = raw.get("counters") if isinstance(raw.get("counters"), dict) else {}
    counters = {cat: max(0, int(counters_in.get(cat, 0))) for cat in CATEGORY_IDS}
    now = _utc_now_iso()
    return {
        "schema_version": SCHEMA_VERSION,
        "code": str(raw.get("code", "PRJ-001")).strip().upper(),
        "slug": slugify(str(raw.get("slug") or raw.get("name") or "project"), fallback="project"),
        "name": str(raw.get("name") or raw.get("code") or "Untitled Project").strip(),
        "description": str(raw.get("description") or "").strip(),
        "counters": counters,
        "created_at": str(raw.get("created_at") or now),
        "updated_at": str(raw.get("updated_at") or now),
    }


def normalize_element_schema(raw: Dict[str, Any], code: str, category: str) -> Dict[str, Any]:
    """Normalize <CODE>.json keeping strictly pure, model-agnostic fields (DAT-03)."""
    cat = validate_category(category)
    prefix = prefix_for_category(cat)
    now = _utc_now_iso()

    raw_tags = raw.get("tags", [])
    if isinstance(raw_tags, str):
        tags = [t.strip() for t in raw_tags.split(",") if t.strip()]
    elif isinstance(raw_tags, list):
        tags = [str(t).strip() for t in raw_tags if str(t).strip()]
    else:
        tags = []
    # Deduplicate preserving order
    dedup_tags = list(dict.fromkeys(tags))

    raw_refs = raw.get("references", [])
    refs: List[Dict[str, Any]] = []
    if isinstance(raw_refs, list):
        for idx, ref in enumerate(raw_refs, start=1):
            if not isinstance(ref, dict):
                continue
            rel_path = str(ref.get("path") or "").replace("\\", "/").lstrip("/")
            if not rel_path:
                continue
            try:
                weight = float(ref.get("weight", 1.0))
            except (TypeError, ValueError):
                weight = 1.0
            weight = round(max(0.05, min(2.0, weight)), 3)
            refs.append(
                {
                    "id": str(ref.get("id") or f"ref_{idx:02d}").strip(),
                    "path": rel_path,
                    "role": validate_role(ref.get("role"), cat),
                    "weight": weight,
                    "caption": str(ref.get("caption") or "").strip(),
                }
            )

    alias = sanitize_alias(str(raw.get("alias") or raw.get("name") or code), fallback=code.lower())
    return {
        "schema_version": SCHEMA_VERSION,
        "code": code.upper(),
        "category": cat,
        "prefix": prefix,
        "alias": alias,
        "name": str(raw.get("name") or code).strip(),
        "description": str(raw.get("description") or "").strip(),
        "avoid": str(raw.get("avoid") or "").strip(),
        "audio_notes": str(raw.get("audio_notes") or "").strip(),
        "tags": dedup_tags,
        "references": refs,
        "created_at": str(raw.get("created_at") or now),
        "updated_at": str(raw.get("updated_at") or now),
    }


class StoryStorage:
    """File-system persistence layer for RawOrganizerStory projects and elements."""

    def __init__(self, projects_root: str | Path):
        self.projects_root = Path(projects_root).resolve()
        self.projects_root.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------
    # Path safety helpers
    # ------------------------------------------------------------------
    def _safe_resolve(self, base: Path, relative_path: str | Path) -> Path:
        base_resolved = base.resolve()
        candidate = (base_resolved / Path(relative_path)).resolve()
        try:
            candidate.relative_to(base_resolved)
        except ValueError as exc:
            raise ValueError(f"Unsafe path traversal blocked: {relative_path}") from exc
        return candidate

    def get_project_dir(self, project_id: str) -> Path:
        """Resolve a project directory by folder name (PRJ-001_demo) or code (PRJ-001)."""
        if not project_id or not isinstance(project_id, str):
            raise FileNotFoundError("Empty project identifier")
        key = project_id.strip()

        # Direct folder match
        direct = self._safe_resolve(self.projects_root, key)
        if direct.is_dir() and (direct / "project.json").is_file():
            return direct

        # Match by project code (e.g. PRJ-001)
        upper = key.upper()
        for child in sorted(self.projects_root.iterdir()):
            pj = child / "project.json"
            if child.is_dir() and pj.is_file():
                try:
                    meta = _read_json(pj)
                    if str(meta.get("code", "")).upper() == upper:
                        return child
                except Exception:
                    continue

        raise FileNotFoundError(f"Project not found: {project_id}")

    # ------------------------------------------------------------------
    # Project CRUD (DAT-01, DAT-02)
    # ------------------------------------------------------------------
    def _next_project_number(self) -> int:
        highest = 0
        for child in self.projects_root.iterdir():
            if not child.is_dir():
                continue
            pj = child / "project.json"
            if pj.is_file():
                try:
                    num = parse_project_code(str(_read_json(pj).get("code", "")))
                    if num and num > highest:
                        highest = num
                except Exception:
                    pass
            prefix_part = child.name.split("_", 1)[0]
            num_dir = parse_project_code(prefix_part)
            if num_dir and num_dir > highest:
                highest = num_dir
        return highest + 1

    def list_projects(self) -> List[Dict[str, Any]]:
        """List all valid projects sorted by code."""
        items: List[Dict[str, Any]] = []
        for child in sorted(self.projects_root.iterdir()):
            pj = child / "project.json"
            if not (child.is_dir() and pj.is_file()):
                continue
            try:
                meta = normalize_project_schema(_read_json(pj))
            except Exception:
                continue
            elem_count = sum(
                len(list((child / "elements" / cat).glob("*.json")))
                for cat in CATEGORY_IDS
                if (child / "elements" / cat).is_dir()
            )
            items.append(
                {
                    "folder_id": child.name,
                    **meta,
                    "element_count": elem_count,
                }
            )
        items.sort(key=lambda x: x["code"])
        return items

    def get_project(self, project_id: str) -> Dict[str, Any]:
        """Load project.json metadata including folder_id."""
        pdir = self.get_project_dir(project_id)
        meta = normalize_project_schema(_read_json(pdir / "project.json"))
        return {"folder_id": pdir.name, "project_dir": str(pdir), **meta}

    def create_project(
        self,
        name: str,
        description: str = "",
        slug: Optional[str] = None,
        code: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Create a new project directory scaffold with project.json."""
        prj_code = code.strip().upper() if code and parse_project_code(code) else format_project_code(self._next_project_number())
        prj_slug = slugify(slug or name, fallback="story")
        folder_name = f"{prj_code}_{prj_slug}"
        pdir = self._safe_resolve(self.projects_root, folder_name)
        if pdir.exists():
            # Guarantee uniqueness if same code+slug exists
            prj_code = format_project_code(self._next_project_number())
            folder_name = f"{prj_code}_{prj_slug}"
            pdir = self._safe_resolve(self.projects_root, folder_name)

        for cat in CATEGORY_IDS:
            (pdir / "elements" / cat).mkdir(parents=True, exist_ok=True)
        (pdir / "assets" / ".thumbs").mkdir(parents=True, exist_ok=True)

        now = _utc_now_iso()
        meta = normalize_project_schema(
            {
                "code": prj_code,
                "slug": prj_slug,
                "name": name.strip() or prj_code,
                "description": description.strip(),
                "counters": {cat: 0 for cat in CATEGORY_IDS},
                "created_at": now,
                "updated_at": now,
            }
        )
        _atomic_write_json(pdir / "project.json", meta)
        return {"folder_id": pdir.name, "project_dir": str(pdir), **meta}

    def update_project(
        self,
        project_id: str,
        name: Optional[str] = None,
        description: Optional[str] = None,
    ) -> Dict[str, Any]:
        pdir = self.get_project_dir(project_id)
        pj = pdir / "project.json"
        meta = normalize_project_schema(_read_json(pj))
        if name is not None and name.strip():
            meta["name"] = name.strip()
        if description is not None:
            meta["description"] = description.strip()
        meta["updated_at"] = _utc_now_iso()
        _atomic_write_json(pj, meta)
        return {"folder_id": pdir.name, "project_dir": str(pdir), **meta}

    def duplicate_project(self, project_id: str, new_name: Optional[str] = None) -> Dict[str, Any]:
        """Clone an existing project (elements + assets) under a new PRJ-XXX code."""
        src_dir = self.get_project_dir(project_id)
        src_meta = normalize_project_schema(_read_json(src_dir / "project.json"))

        target_name = (new_name or f"{src_meta['name']} (Copia)").strip()
        new_code = format_project_code(self._next_project_number())
        new_slug = slugify(target_name, fallback=src_meta["slug"] or "copy")
        folder_name = f"{new_code}_{new_slug}"
        dst_dir = self._safe_resolve(self.projects_root, folder_name)
        if dst_dir.exists():
            new_code = format_project_code(self._next_project_number())
            folder_name = f"{new_code}_{new_slug}"
            dst_dir = self._safe_resolve(self.projects_root, folder_name)

        shutil.copytree(src_dir, dst_dir)

        now = _utc_now_iso()
        new_meta = normalize_project_schema(
            {
                **src_meta,
                "code": new_code,
                "slug": new_slug,
                "name": target_name,
                "created_at": now,
                "updated_at": now,
            }
        )
        _atomic_write_json(dst_dir / "project.json", new_meta)
        return {"folder_id": dst_dir.name, "project_dir": str(dst_dir), **new_meta}

    def delete_project(self, project_id: str) -> bool:
        pdir = self.get_project_dir(project_id)
        shutil.rmtree(pdir)
        return True

    # ------------------------------------------------------------------
    # Element CRUD (DAT-03)
    # ------------------------------------------------------------------
    def _element_path(self, pdir: Path, code: str) -> Path:
        parsed = parse_code(code)
        if not parsed:
            raise ValueError(f"Invalid element code: {code}")
        cat, _ = parsed
        return self._safe_resolve(pdir / "elements" / cat, f"{code.upper()}.json")

    def _allocate_next_code(self, pdir: Path, category: str) -> str:
        cat = validate_category(category)
        pj = pdir / "project.json"
        meta = normalize_project_schema(_read_json(pj))
        highest = meta["counters"].get(cat, 0)
        cat_dir = pdir / "elements" / cat
        if cat_dir.is_dir():
            for fp in cat_dir.glob("*.json"):
                parsed = parse_code(fp.stem)
                if parsed and parsed[0] == cat and parsed[1] > highest:
                    highest = parsed[1]
        next_num = highest + 1
        meta["counters"][cat] = next_num
        meta["updated_at"] = _utc_now_iso()
        _atomic_write_json(pj, meta)
        return format_code(cat, next_num)

    def _sync_counter_at_least(self, pdir: Path, category: str, number: int) -> None:
        pj = pdir / "project.json"
        meta = normalize_project_schema(_read_json(pj))
        if number > meta["counters"].get(category, 0):
            meta["counters"][category] = number
        meta["updated_at"] = _utc_now_iso()
        _atomic_write_json(pj, meta)

    def list_elements(self, project_id: str, category: Optional[str] = None) -> List[Dict[str, Any]]:
        pdir = self.get_project_dir(project_id)
        cats = (validate_category(category),) if category else CATEGORY_IDS
        result: List[Dict[str, Any]] = []
        for cat in cats:
            cat_dir = pdir / "elements" / cat
            if not cat_dir.is_dir():
                continue
            for fp in sorted(cat_dir.glob("*.json")):
                try:
                    raw = _read_json(fp)
                    code = str(raw.get("code") or fp.stem).upper()
                    result.append(normalize_element_schema(raw, code=code, category=cat))
                except Exception:
                    continue
        return result

    def get_element(self, project_id: str, code: str) -> Dict[str, Any]:
        pdir = self.get_project_dir(project_id)
        ep = self._element_path(pdir, code)
        if not ep.is_file():
            raise FileNotFoundError(f"Element '{code}' not found in project '{project_id}'")
        parsed = parse_code(code)
        assert parsed is not None
        return normalize_element_schema(_read_json(ep), code=code.upper(), category=parsed[0])

    def find_element(
        self,
        project_id: str,
        token: str,
        expected_prefix: Optional[str] = None,
    ) -> Tuple[Optional[Dict[str, Any]], bool]:
        """Lookup an element by exact code or alias.

        Returns (element_or_None, prefix_mismatch_bool).
        """
        needle = token.strip().lower()
        if not needle:
            return None, False

        elements = self.list_elements(project_id)

        # Priority 1: exact match with expected prefix
        if expected_prefix:
            for el in elements:
                if el["prefix"] == expected_prefix and (
                    el["code"].lower() == needle or el["alias"].lower() == needle
                ):
                    return el, False

        # Priority 2: exact match across all categories (flags prefix mismatch if expected_prefix set)
        for el in elements:
            if el["code"].lower() == needle or el["alias"].lower() == needle:
                mismatch = bool(expected_prefix and el["prefix"] != expected_prefix)
                return el, mismatch

        return None, False

    def save_element(
        self,
        project_id: str,
        data: Dict[str, Any],
        code: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Create or update an element as a pure atomic JSON file (DAT-03)."""
        pdir = self.get_project_dir(project_id)
        requested_code = (code or data.get("code") or "").strip().upper()

        if requested_code:
            parsed = parse_code(requested_code)
            if not parsed:
                raise ValueError(f"Invalid element code format: '{requested_code}' (expected e.g. CHR-001)")
            cat, num = parsed
            if data.get("category") and validate_category(str(data["category"])) != cat:
                raise ValueError(f"Code '{requested_code}' does not match category '{data['category']}'")
            target_code = format_code(cat, num)
            self._sync_counter_at_least(pdir, cat, num)
        else:
            cat = validate_category(str(data.get("category", "")))
            target_code = self._allocate_next_code(pdir, cat)

        ep = self._element_path(pdir, target_code)
        existing_created_at: Optional[str] = None
        if ep.is_file():
            try:
                existing_created_at = str(_read_json(ep).get("created_at") or "")
            except Exception:
                existing_created_at = None

        payload = dict(data)
        if existing_created_at:
            payload["created_at"] = existing_created_at
        payload["updated_at"] = _utc_now_iso()

        normalized = normalize_element_schema(payload, code=target_code, category=cat)
        _atomic_write_json(ep, normalized)
        return normalized

    def delete_element(self, project_id: str, code: str) -> bool:
        """Delete an element JSON and its local asset directory."""
        pdir = self.get_project_dir(project_id)
        ep = self._element_path(pdir, code)
        if not ep.is_file():
            return False
        ep.unlink()
        asset_dir = self._safe_resolve(pdir / "assets", code.upper())
        if asset_dir.is_dir():
            shutil.rmtree(asset_dir)
        thumbs_dir = pdir / "assets" / ".thumbs"
        if thumbs_dir.is_dir():
            for th in thumbs_dir.glob(f"{code.upper()}_*"):
                try:
                    th.unlink()
                except OSError:
                    pass
        return True

    # ------------------------------------------------------------------
    # Reference Images Management (DAT-04)
    # ------------------------------------------------------------------
    def resolve_asset_path(self, project_id: str, rel_path: str) -> Path:
        pdir = self.get_project_dir(project_id)
        return self._safe_resolve(pdir, rel_path)

    def add_reference_bytes(
        self,
        project_id: str,
        code: str,
        filename: str,
        raw_bytes: bytes,
        role: Optional[str] = None,
        weight: float = 1.0,
        caption: str = "",
        replace_role: bool = False,
    ) -> Dict[str, Any]:
        """Store an uploaded reference image under assets/<CODE>/ and attach it to the element."""
        pdir = self.get_project_dir(project_id)
        el = self.get_element(project_id, code)
        cat = el["category"]
        resolved_role = validate_role(role, cat)

        if replace_role:
            same_slot_roles = {resolved_role}
            if resolved_role in FIRST_FRAME_ROLES:
                same_slot_roles.update(FIRST_FRAME_ROLES)
            elif resolved_role in LAST_FRAME_ROLES:
                same_slot_roles.update(LAST_FRAME_ROLES)

            kept = []
            for old_ref in el["references"]:
                if old_ref.get("role") in same_slot_roles:
                    try:
                        old_fp = self._safe_resolve(pdir, old_ref["path"])
                        if old_fp.is_file():
                            old_fp.unlink()
                    except Exception:
                        pass
                else:
                    kept.append(old_ref)
            el["references"] = kept

        safe_name = _safe_filename(filename)
        next_idx = len(el["references"]) + 1
        ref_id = f"ref_{next_idx:02d}"
        existing_ids = {r["id"] for r in el["references"]}
        while ref_id in existing_ids:
            next_idx += 1
            ref_id = f"ref_{next_idx:02d}"

        dest_name = f"{ref_id}_{safe_name}"
        rel_path = f"assets/{el['code']}/{dest_name}"
        abs_dest = self._safe_resolve(pdir, rel_path)
        abs_dest.parent.mkdir(parents=True, exist_ok=True)
        abs_dest.write_bytes(raw_bytes)

        # Generate UI thumbnail silently if Pillow is available
        thumb_path = pdir / "assets" / ".thumbs" / f"{el['code']}_{Path(dest_name).stem}.webp"
        try:
            generate_thumbnail(abs_dest, thumb_path)
        except Exception:
            pass

        ref_entry = {
            "id": ref_id,
            "path": rel_path,
            "role": resolved_role,
            "weight": round(max(0.05, min(2.0, float(weight))), 3),
            "caption": caption.strip() or Path(filename).stem,
        }
        # Keep firstframe before lastframe on KFR elements for predictable batch/thumbnail order
        if cat == "KFR" and resolved_role in FIRST_FRAME_ROLES:
            el["references"].insert(0, ref_entry)
        else:
            el["references"].append(ref_entry)
        return self.save_element(project_id, el, code=el["code"])

    def add_reference_from_path(
        self,
        project_id: str,
        code: str,
        src_path: str | Path,
        role: Optional[str] = None,
        weight: float = 1.0,
        caption: str = "",
    ) -> Dict[str, Any]:
        src = Path(src_path)
        if not src.is_file():
            raise FileNotFoundError(f"Reference image file not found: {src}")
        return self.add_reference_bytes(
            project_id=project_id,
            code=code,
            filename=src.name,
            raw_bytes=src.read_bytes(),
            role=role,
            weight=weight,
            caption=caption,
        )

    def remove_reference(self, project_id: str, code: str, ref_id: str) -> Dict[str, Any]:
        pdir = self.get_project_dir(project_id)
        el = self.get_element(project_id, code)
        kept = []
        removed_paths = []
        for r in el["references"]:
            if r["id"] == ref_id:
                removed_paths.append(r["path"])
            else:
                kept.append(r)
        el["references"] = kept
        updated = self.save_element(project_id, el, code=el["code"])
        for rel in removed_paths:
            try:
                fp = self._safe_resolve(pdir, rel)
                if fp.is_file():
                    fp.unlink()
            except Exception:
                pass
        return updated

    def get_thumbnail_or_asset_path(self, project_id: str, rel_path: str, prefer_thumb: bool = False) -> Path:
        pdir = self.get_project_dir(project_id)
        asset = self._safe_resolve(pdir, rel_path)
        if prefer_thumb:
            parts = Path(rel_path).parts
            if len(parts) >= 3 and parts[0] == "assets":
                code_part = parts[1]
                stem = Path(parts[-1]).stem
                for ext in (".webp", ".png"):
                    cand = self._safe_resolve(pdir / "assets" / ".thumbs", f"{code_part}_{stem}{ext}")
                    if cand.is_file():
                        return cand
        return asset
