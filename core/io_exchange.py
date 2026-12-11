"""Import/Export engine for Story Bible elements and full projects (DAT-05).

Supports:
  - Pure element JSON export/import (.json)
  - Portable element bundle (.ros.zip: element.json + assets/<CODE>/*)
  - Full project bundle (.ros-project.zip: project.json + elements/* + assets/*)
  - Collision policies: 'renumber' (default, safe) or 'overwrite'.
  - Strict Zip-Slip path sanitization on every archive entry.
"""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List, Optional, Tuple

from .image_utils import generate_thumbnail
from .storage import StoryStorage, normalize_element_schema, normalize_project_schema
from .taxonomy import CATEGORY_IDS, parse_code, validate_category


def _is_safe_zip_member(member_name: str) -> bool:
    if not member_name or member_name.endswith("/"):
        return False
    p = PurePosixPath(member_name.replace("\\", "/"))
    if p.is_absolute() or ".." in p.parts:
        return False
    return True


# =============================================================================
# EXPORT
# =============================================================================
def export_element_json(storage: StoryStorage, project_id: str, code: str) -> Dict[str, Any]:
    """Return a pure model-agnostic element dict ready for JSON serialization."""
    return storage.get_element(project_id, code)


def export_element_zip(storage: StoryStorage, project_id: str, code: str) -> bytes:
    """Export an element JSON together with all its local reference images as a .ros.zip."""
    el = storage.get_element(project_id, code)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        manifest = {
            "format": "ros_element_bundle",
            "schema_version": "1.0",
            "code": el["code"],
            "category": el["category"],
        }
        zf.writestr("manifest.json", json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
        zf.writestr("element.json", json.dumps(el, indent=2, ensure_ascii=False) + "\n")

        for ref in el.get("references", []):
            rel = ref.get("path", "")
            if not rel:
                continue
            try:
                abs_fp = storage.resolve_asset_path(project_id, rel)
                if abs_fp.is_file():
                    zf.writestr(rel.replace("\\", "/"), abs_fp.read_bytes())
            except Exception:
                continue

    return buf.getvalue()


def export_project_zip(storage: StoryStorage, project_id: str) -> bytes:
    """Export an entire project (project.json, all elements, all assets excluding thumbnails)."""
    pdir = storage.get_project_dir(project_id)
    meta = storage.get_project(project_id)
    elements = storage.list_elements(project_id)

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        manifest = {
            "format": "ros_project_bundle",
            "schema_version": "1.0",
            "code": meta["code"],
            "slug": meta["slug"],
            "element_count": len(elements),
        }
        zf.writestr("manifest.json", json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
        zf.writestr(
            "project.json",
            json.dumps(normalize_project_schema(meta), indent=2, ensure_ascii=False) + "\n",
        )
        for el in elements:
            arc_el = f"elements/{el['category']}/{el['code']}.json"
            zf.writestr(arc_el, json.dumps(el, indent=2, ensure_ascii=False) + "\n")
            for ref in el.get("references", []):
                rel = ref.get("path", "")
                if not rel:
                    continue
                try:
                    abs_fp = storage.resolve_asset_path(project_id, rel)
                    if abs_fp.is_file():
                        zf.writestr(rel.replace("\\", "/"), abs_fp.read_bytes())
                except Exception:
                    continue

    return buf.getvalue()


# =============================================================================
# IMPORT
# =============================================================================
def _element_exists(storage: StoryStorage, project_id: str, code: str) -> bool:
    try:
        storage.get_element(project_id, code)
        return True
    except FileNotFoundError:
        return False


def _save_imported_element(
    storage: StoryStorage,
    project_id: str,
    raw_item: Dict[str, Any],
    collision_policy: str = "renumber",
    asset_blobs: Optional[Dict[str, bytes]] = None,
) -> Tuple[Dict[str, Any], Optional[Tuple[str, str]]]:
    """Import one element dict (+ optional binary asset map) into project_id.

    Returns (saved_element, (old_code, new_code) if renumbered else None).
    """
    policy = (collision_policy or "renumber").strip().lower()
    if policy not in ("renumber", "overwrite"):
        raise ValueError(f"Unsupported collision_policy: {collision_policy}")

    raw_code = str(raw_item.get("code") or "").strip().upper()
    parsed = parse_code(raw_code) if raw_code else None
    cat = validate_category(str(raw_item.get("category") or (parsed[0] if parsed else "")))
    if parsed and parsed[0] != cat:
        raw_code = ""

    renumbered: Optional[Tuple[str, str]] = None
    target_code: Optional[str] = raw_code or None

    if target_code and _element_exists(storage, project_id, target_code):
        if policy == "renumber":
            target_code = None  # Force auto-allocation of next free code

    # Prepare data without assets first so we know final target_code
    item_copy = dict(raw_item)
    orig_refs = list(item_copy.get("references") or [])
    item_copy["category"] = cat
    item_copy["code"] = target_code or ""
    item_copy["references"] = []

    saved = storage.save_element(project_id, item_copy, code=target_code)
    final_code = saved["code"]
    if raw_code and raw_code != final_code:
        renumbered = (raw_code, final_code)

    # Restore references (rewriting asset paths to assets/<FINAL_CODE>/ when present)
    pdir = storage.get_project_dir(project_id)
    restored_refs: List[Dict[str, Any]] = []
    blobs = asset_blobs or {}

    for idx, ref in enumerate(orig_refs, start=1):
        if not isinstance(ref, dict):
            continue
        orig_path = str(ref.get("path") or "").replace("\\", "/").lstrip("/")
        if not orig_path:
            continue
        filename = Path(orig_path).name
        new_rel = f"assets/{final_code}/{filename}"

        blob = blobs.get(orig_path)
        if blob is not None:
            dest = storage.resolve_asset_path(project_id, new_rel)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(blob)
            thumb = pdir / "assets" / ".thumbs" / f"{final_code}_{Path(filename).stem}.webp"
            try:
                generate_thumbnail(dest, thumb)
            except Exception:
                pass
            ref_path_to_store = new_rel
        else:
            # Keep path only if no binary assets were supplied (JSON-only import)
            ref_path_to_store = new_rel if renumbered else orig_path

        restored_refs.append(
            {
                "id": str(ref.get("id") or f"ref_{idx:02d}"),
                "path": ref_path_to_store,
                "role": ref.get("role"),
                "weight": ref.get("weight", 1.0),
                "caption": ref.get("caption", ""),
            }
        )

    if restored_refs:
        saved["references"] = restored_refs
        saved = storage.save_element(project_id, saved, code=final_code)

    return saved, renumbered


def import_element_json(
    storage: StoryStorage,
    project_id: str,
    payload: Dict[str, Any] | List[Dict[str, Any]],
    collision_policy: str = "renumber",
) -> Dict[str, Any]:
    """Import one element JSON dict, a list of elements, or a project-style JSON dump."""
    if isinstance(payload, list):
        items = payload
    elif isinstance(payload, dict) and isinstance(payload.get("elements"), list):
        items = payload["elements"]
    elif isinstance(payload, dict):
        items = [payload]
    else:
        raise ValueError("JSON payload must be an object or list of element objects.")

    imported_codes: List[str] = []
    renumbered_map: Dict[str, str] = {}
    warnings: List[str] = []

    for item in items:
        if not isinstance(item, dict):
            warnings.append("Skipped non-object entry in JSON import.")
            continue
        saved, ren = _save_imported_element(storage, project_id, item, collision_policy=collision_policy)
        imported_codes.append(saved["code"])
        if ren:
            renumbered_map[ren[0]] = ren[1]

    return {
        "imported_count": len(imported_codes),
        "imported_codes": imported_codes,
        "renumbered": renumbered_map,
        "warnings": warnings,
    }


def import_element_zip(
    storage: StoryStorage,
    project_id: str,
    zip_bytes: bytes,
    collision_policy: str = "renumber",
) -> Dict[str, Any]:
    """Import a .ros.zip element bundle (element.json + assets)."""
    with zipfile.ZipFile(io.BytesIO(zip_bytes), mode="r") as zf:
        names = [n for n in zf.namelist() if _is_safe_zip_member(n)]
        if "element.json" not in names:
            raise ValueError("Invalid .ros.zip bundle: missing 'element.json'")
        raw_el = json.loads(zf.read("element.json").decode("utf-8"))
        blobs: Dict[str, bytes] = {}
        for name in names:
            norm = name.replace("\\", "/").lstrip("/")
            if norm.startswith("assets/"):
                blobs[norm] = zf.read(name)

    saved, ren = _save_imported_element(
        storage,
        project_id,
        raw_el,
        collision_policy=collision_policy,
        asset_blobs=blobs,
    )
    return {
        "imported_count": 1,
        "imported_codes": [saved["code"]],
        "renumbered": {ren[0]: ren[1]} if ren else {},
        "warnings": [],
    }


def import_project_zip(
    storage: StoryStorage,
    zip_bytes: bytes,
    collision_policy: str = "renumber",
) -> Dict[str, Any]:
    """Import a full .ros-project.zip archive as a new or overwritten project."""
    policy = (collision_policy or "renumber").strip().lower()
    if policy not in ("renumber", "overwrite"):
        raise ValueError(f"Unsupported collision_policy: {collision_policy}")

    with zipfile.ZipFile(io.BytesIO(zip_bytes), mode="r") as zf:
        names = [n for n in zf.namelist() if _is_safe_zip_member(n)]
        if "project.json" not in names:
            raise ValueError("Invalid .ros-project.zip bundle: missing 'project.json'")

        raw_proj = normalize_project_schema(json.loads(zf.read("project.json").decode("utf-8")))
        blobs: Dict[str, bytes] = {}
        element_payloads: List[Dict[str, Any]] = []

        for name in sorted(names):
            norm = name.replace("\\", "/").lstrip("/")
            if norm.startswith("elements/") and norm.endswith(".json"):
                element_payloads.append(json.loads(zf.read(name).decode("utf-8")))
            elif norm.startswith("assets/") and "/.thumbs/" not in norm:
                blobs[norm] = zf.read(name)

    # Check if project code already exists
    target_code: Optional[str] = raw_proj["code"]
    try:
        existing = storage.get_project(raw_proj["code"])
        if policy == "overwrite":
            storage.delete_project(existing["folder_id"])
        else:
            target_code = None  # Auto-assign next PRJ-XXX
    except FileNotFoundError:
        pass

    created = storage.create_project(
        name=raw_proj["name"],
        description=raw_proj.get("description", ""),
        slug=raw_proj.get("slug"),
        code=target_code,
    )
    folder_id = created["folder_id"]

    imported_codes: List[str] = []
    for raw_el in element_payloads:
        saved, _ = _save_imported_element(
            storage,
            folder_id,
            raw_el,
            collision_policy="overwrite",
            asset_blobs=blobs,
        )
        imported_codes.append(saved["code"])

    return {
        "project": storage.get_project(folder_id),
        "imported_count": len(imported_codes),
        "imported_codes": imported_codes,
    }
