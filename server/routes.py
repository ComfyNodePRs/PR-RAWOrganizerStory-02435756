"""ComfyUI PromptServer REST API routes for UI-01..07, DAT-01..05, and LLM-04..05."""

from __future__ import annotations

import asyncio
import io
import json
import mimetypes
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

try:
    from ..core.clip_registry import get_or_load_clip
    from ..core.image_utils import load_image_pil
    from ..core.io_exchange import (
        export_element_json,
        export_element_zip,
        export_project_zip,
        import_element_json,
        import_element_zip,
        import_project_zip,
    )
    from ..core.taxonomy import CATEGORIES, VALID_ROLES
    from ..llm.local_loader import analyze_image_with_comfy_clip, enhance_description_with_comfy_clip
    from ..llm.profiles import ProfileRegistry
    from ..nodes.paths import PROFILES_DIR, get_storage
except ImportError:
    from core.clip_registry import get_or_load_clip
    from core.image_utils import load_image_pil
    from core.io_exchange import (
        export_element_json,
        export_element_zip,
        export_project_zip,
        import_element_json,
        import_element_zip,
        import_project_zip,
    )
    from core.taxonomy import CATEGORIES, VALID_ROLES
    from llm.local_loader import analyze_image_with_comfy_clip, enhance_description_with_comfy_clip
    from llm.profiles import ProfileRegistry
    from nodes.paths import PROFILES_DIR, get_storage

_ROUTES_REGISTERED = False


def register_routes() -> bool:
    """Register /ros/api/* endpoints on ComfyUI's aiohttp PromptServer."""
    global _ROUTES_REGISTERED
    if _ROUTES_REGISTERED:
        return True

    try:
        from aiohttp import web  # type: ignore
        from server import PromptServer  # type: ignore
    except ImportError:
        return False

    if getattr(PromptServer, "instance", None) is None:
        return False

    routes = PromptServer.instance.routes

    def _error(msg: str, status: int = 400) -> Any:
        return web.json_response({"ok": False, "error": msg}, status=status)

    # ------------------------------------------------------------------
    # Taxonomy & Profiles CRUD / Import / Export (LLM-04 / UI-06)
    # ------------------------------------------------------------------
    @routes.get("/ros/api/taxonomy")
    async def api_taxonomy(request):
        return web.json_response(
            {
                "ok": True,
                "categories": list(CATEGORIES),
                "roles": list(VALID_ROLES),
            }
        )

    @routes.get("/ros/api/profiles")
    async def api_profiles(request):
        try:
            reg = ProfileRegistry(PROFILES_DIR)
            return web.json_response({"ok": True, "profiles": reg.list_profiles()})
        except Exception as exc:
            return _error(str(exc), status=500)

    @routes.post("/ros/api/profiles")
    async def api_save_profile(request):
        try:
            body = await request.json()
            reg = ProfileRegistry(PROFILES_DIR)
            saved = reg.save_profile(body, profile_id=body.get("profile_id") or None)
            return web.json_response({"ok": True, "profile": saved})
        except Exception as exc:
            return _error(str(exc), status=400)

    @routes.delete("/ros/api/profiles/{profile_id}")
    async def api_delete_profile(request):
        try:
            pid = request.match_info["profile_id"]
            reg = ProfileRegistry(PROFILES_DIR)
            deleted = reg.delete_profile(pid)
            if not deleted:
                return _error(f"Profile '{pid}' not found.", status=404)
            return web.json_response({"ok": True})
        except Exception as exc:
            return _error(str(exc), status=400)

    @routes.get("/ros/api/profiles/{profile_id}/export")
    async def api_export_profile(request):
        try:
            pid = request.match_info["profile_id"]
            reg = ProfileRegistry(PROFILES_DIR)
            prof = reg.get_profile(pid)
            return web.Response(
                text=json.dumps(prof, indent=2, ensure_ascii=False) + "\n",
                content_type="application/json",
                headers={"Content-Disposition": f'attachment; filename="{prof["profile_id"]}.json"'},
            )
        except FileNotFoundError as exc:
            return _error(str(exc), status=404)
        except Exception as exc:
            return _error(str(exc), status=400)

    @routes.post("/ros/api/profiles/import")
    async def api_import_profile(request):
        try:
            policy = request.query.get("collision_policy", "rename")
            reg = ProfileRegistry(PROFILES_DIR)
            ctype = request.content_type or ""
            if "multipart/" in ctype:
                reader = await request.multipart()
                raw_bytes = b""
                while True:
                    field = await reader.next()
                    if field is None:
                        break
                    if field.name == "file":
                        raw_bytes = await field.read()
                    elif field.name == "collision_policy":
                        policy = (await field.text()).strip() or policy
                if not raw_bytes:
                    return _error("No profile .json file uploaded.")
                payload = json.loads(raw_bytes.decode("utf-8"))
            else:
                body = await request.json()
                if isinstance(body, dict) and "payload" in body:
                    policy = str(body.get("collision_policy") or policy)
                    payload = body["payload"]
                else:
                    payload = body
            report = reg.import_profile(payload, collision_policy=policy)
            return web.json_response({"ok": True, "report": report})
        except Exception as exc:
            return _error(str(exc), status=400)

    # ------------------------------------------------------------------
    # Projects CRUD + Duplicate + Open Folder
    # ------------------------------------------------------------------
    @routes.get("/ros/api/projects")
    async def api_list_projects(request):
        try:
            storage = get_storage()
            return web.json_response({"ok": True, "projects": storage.list_projects()})
        except Exception as exc:
            return _error(str(exc), status=500)

    @routes.post("/ros/api/projects")
    async def api_create_project(request):
        try:
            body = await request.json()
            name = str(body.get("name") or "").strip()
            if not name:
                return _error("Project 'name' is required.")
            storage = get_storage()
            created = storage.create_project(
                name=name,
                description=str(body.get("description") or ""),
                slug=body.get("slug"),
            )
            return web.json_response({"ok": True, "project": created}, status=201)
        except Exception as exc:
            return _error(str(exc), status=400)

    @routes.put("/ros/api/projects/{project_id}")
    async def api_update_project(request):
        try:
            pid = request.match_info["project_id"]
            body = await request.json()
            storage = get_storage()
            updated = storage.update_project(
                pid,
                name=body.get("name"),
                description=body.get("description"),
            )
            return web.json_response({"ok": True, "project": updated})
        except FileNotFoundError as exc:
            return _error(str(exc), status=404)
        except Exception as exc:
            return _error(str(exc), status=400)

    @routes.post("/ros/api/projects/{project_id}/duplicate")
    async def api_duplicate_project(request):
        try:
            pid = request.match_info["project_id"]
            body = await request.json() if request.can_read_body else {}
            new_name = str(body.get("name") or "").strip() or None
            storage = get_storage()
            cloned = storage.duplicate_project(pid, new_name=new_name)
            return web.json_response({"ok": True, "project": cloned}, status=201)
        except FileNotFoundError as exc:
            return _error(str(exc), status=404)
        except Exception as exc:
            return _error(str(exc), status=400)

    @routes.delete("/ros/api/projects/{project_id}")
    async def api_delete_project(request):
        try:
            pid = request.match_info["project_id"]
            storage = get_storage()
            storage.delete_project(pid)
            return web.json_response({"ok": True})
        except FileNotFoundError as exc:
            return _error(str(exc), status=404)
        except Exception as exc:
            return _error(str(exc), status=400)

    @routes.post("/ros/api/open_folder")
    async def api_open_folder(request):
        """Open the active project folder (or root projects folder) in the OS file explorer."""
        try:
            body = await request.json() if request.can_read_body else {}
            pid = str(body.get("project_id") or "").strip()
            storage = get_storage()
            if pid:
                try:
                    target = storage.get_project_dir(pid)
                except FileNotFoundError:
                    target = storage.projects_root
            else:
                target = storage.projects_root

            target.mkdir(parents=True, exist_ok=True)
            if sys.platform.startswith("win"):
                os.startfile(str(target))  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(target)])
            else:
                subprocess.Popen(["xdg-open", str(target)])
            return web.json_response({"ok": True, "path": str(target)})
        except Exception as exc:
            return _error(str(exc), status=500)

    # ------------------------------------------------------------------
    # Elements CRUD (Pure Model-Agnostic DAT-03)
    # ------------------------------------------------------------------
    @routes.get("/ros/api/projects/{project_id}/elements")
    async def api_list_elements(request):
        try:
            pid = request.match_info["project_id"]
            category = request.query.get("category") or None
            storage = get_storage()
            elements = storage.list_elements(pid, category=category)
            return web.json_response({"ok": True, "elements": elements})
        except FileNotFoundError as exc:
            return _error(str(exc), status=404)
        except Exception as exc:
            return _error(str(exc), status=400)

    @routes.post("/ros/api/projects/{project_id}/elements")
    async def api_save_element(request):
        try:
            pid = request.match_info["project_id"]
            body = await request.json()
            storage = get_storage()
            saved = storage.save_element(pid, body, code=body.get("code") or None)
            return web.json_response({"ok": True, "element": saved})
        except FileNotFoundError as exc:
            return _error(str(exc), status=404)
        except Exception as exc:
            return _error(str(exc), status=400)

    @routes.delete("/ros/api/projects/{project_id}/elements/{code}")
    async def api_delete_element(request):
        try:
            pid = request.match_info["project_id"]
            code = request.match_info["code"]
            storage = get_storage()
            deleted = storage.delete_element(pid, code)
            if not deleted:
                return _error(f"Element '{code}' not found", status=404)
            return web.json_response({"ok": True})
        except Exception as exc:
            return _error(str(exc), status=400)

    # ------------------------------------------------------------------
    # Reference Images Upload / Removal / Vision Analysis / Serving (DAT-04)
    # ------------------------------------------------------------------
    @routes.post("/ros/api/projects/{project_id}/elements/{code}/upload")
    async def api_upload_reference(request):
        try:
            pid = request.match_info["project_id"]
            code = request.match_info["code"]
            reader = await request.multipart()

            filename = "reference.png"
            raw_bytes = b""
            role = None
            weight = 1.0
            caption = ""
            replace_role = False

            while True:
                field = await reader.next()
                if field is None:
                    break
                if field.name == "file":
                    filename = field.filename or filename
                    raw_bytes = await field.read()
                elif field.name == "role":
                    role = (await field.text()).strip() or None
                elif field.name == "weight":
                    try:
                        weight = float((await field.text()).strip())
                    except ValueError:
                        weight = 1.0
                elif field.name == "caption":
                    caption = (await field.text()).strip()
                elif field.name == "replace_role":
                    replace_role = (await field.text()).strip().lower() in ("1", "true", "yes")

            if not raw_bytes:
                return _error("No image file uploaded.")

            storage = get_storage()
            updated = storage.add_reference_bytes(
                project_id=pid,
                code=code,
                filename=filename,
                raw_bytes=raw_bytes,
                role=role,
                weight=weight,
                caption=caption,
                replace_role=replace_role,
            )
            return web.json_response({"ok": True, "element": updated})
        except FileNotFoundError as exc:
            return _error(str(exc), status=404)
        except Exception as exc:
            return _error(str(exc), status=400)

    @routes.delete("/ros/api/projects/{project_id}/elements/{code}/references/{ref_id}")
    async def api_delete_reference(request):
        try:
            pid = request.match_info["project_id"]
            code = request.match_info["code"]
            ref_id = request.match_info["ref_id"]
            storage = get_storage()
            updated = storage.remove_reference(pid, code, ref_id)
            return web.json_response({"ok": True, "element": updated})
        except FileNotFoundError as exc:
            return _error(str(exc), status=404)
        except Exception as exc:
            return _error(str(exc), status=400)

    @routes.post("/ros/api/analyze_image_preview")
    async def api_analyze_image_preview(request):
        """Analyze an uploaded image blob directly according to target category before saving (UI-04B)."""
        try:
            reader = await request.multipart()
            raw_bytes = b""
            category = "CHR"
            role = "general"
            element_name = ""
            existing_description = ""
            clip_name = None
            clip_type = None

            while True:
                field = await reader.next()
                if field is None:
                    break
                if field.name == "file":
                    raw_bytes = await field.read()
                elif field.name == "category":
                    category = (await field.text()).strip().upper() or "CHR"
                elif field.name == "role":
                    role = (await field.text()).strip() or "general"
                elif field.name == "element_name":
                    element_name = (await field.text()).strip()
                elif field.name == "existing_description":
                    existing_description = (await field.text()).strip()
                elif field.name == "clip_name":
                    clip_name = (await field.text()).strip() or None
                elif field.name == "clip_type":
                    clip_type = (await field.text()).strip() or None

            if not raw_bytes:
                return _error("No image sent for analysis.")

            from PIL import Image, ImageOps  # type: ignore

            with Image.open(io.BytesIO(raw_bytes)) as img:
                pil_img = ImageOps.exif_transpose(img).convert("RGB")

            def _run_preview_analysis():
                clip_obj = get_or_load_clip(clip_name=clip_name, clip_type=clip_type)
                return analyze_image_with_comfy_clip(
                    clip=clip_obj,
                    pil_image=pil_img,
                    category=category,
                    role=role,
                    existing_description=existing_description,
                    element_name=element_name,
                )

            desc = await asyncio.to_thread(_run_preview_analysis)
            return web.json_response({"ok": True, "description": desc})
        except Exception as exc:
            return _error(str(exc), status=400)

    @routes.post("/ros/api/projects/{project_id}/elements/{code}/analyze")
    async def api_analyze_reference(request):
        """Analyze one (or all) reference image(s) using the connected multimodal CLIP and append to description."""
        try:
            pid = request.match_info["project_id"]
            code = request.match_info["code"]
            body = await request.json() if request.can_read_body else {}

            ref_id = str(body.get("ref_id") or "").strip()
            clip_name = str(body.get("clip_name") or "").strip() or None
            clip_type = str(body.get("clip_type") or "").strip() or None
            save_to_element = bool(body.get("save_to_element", True))

            storage = get_storage()
            el = storage.get_element(pid, code)
            refs = el.get("references") or []
            if not refs:
                return _error(f"Element '{code}' has no reference images uploaded.")

            if ref_id:
                targets = [r for r in refs if r["id"] == ref_id]
                if not targets:
                    return _error(f"Reference '{ref_id}' not found in '{code}'.", status=404)
            else:
                targets = list(refs)

            if "existing_description" in body and body["existing_description"] is not None:
                merged_desc = str(body["existing_description"]).strip()
            else:
                merged_desc = str(el.get("description") or "").strip()

            def _run_analysis():
                clip_obj = get_or_load_clip(clip_name=clip_name, clip_type=clip_type)
                added_parts = []
                cur_desc = merged_desc
                for ref in targets:
                    img_path = storage.resolve_asset_path(pid, ref["path"])
                    if not img_path.is_file():
                        continue
                    pil_img = load_image_pil(img_path)
                    desc_chunk = analyze_image_with_comfy_clip(
                        clip=clip_obj,
                        pil_image=pil_img,
                        category=el["category"],
                        role=ref.get("role", "general"),
                        existing_description=cur_desc,
                        element_name=el.get("name", ""),
                    )
                    if desc_chunk:
                        added_parts.append({"ref_id": ref["id"], "text": desc_chunk})
                        cur_desc = f"{cur_desc}\n\n{desc_chunk}" if cur_desc else desc_chunk
                return cur_desc, added_parts

            final_desc, added_parts = await asyncio.to_thread(_run_analysis)

            updated_el = el
            if save_to_element:
                el["description"] = final_desc
                updated_el = storage.save_element(pid, el, code=el["code"])

            return web.json_response(
                {
                    "ok": True,
                    "added_parts": added_parts,
                    "merged_description": final_desc,
                    "element": updated_el,
                }
            )
        except FileNotFoundError as exc:
            return _error(str(exc), status=404)
        except Exception as exc:
            return _error(str(exc), status=400)

    @routes.post("/ros/api/projects/{project_id}/elements/{code}/enhance_description")
    async def api_enhance_description(request):
        """Expand/enrich an element's description text using the connected ComfyUI CLIP (LLM-05)."""
        try:
            pid = request.match_info["project_id"]
            code = request.match_info["code"]
            body = await request.json() if request.can_read_body else {}

            clip_name = str(body.get("clip_name") or "").strip() or None
            clip_type = str(body.get("clip_type") or "").strip() or None
            save_to_element = bool(body.get("save_to_element", False))

            storage = get_storage()
            el = storage.get_element(pid, code)
            source_text = str(body.get("text") if body.get("text") is not None else el.get("description") or "").strip()
            if not source_text:
                return _error("Write a brief idea in the description before clicking 'Expand text'.")

            def _run_expand():
                clip_obj = get_or_load_clip(clip_name=clip_name, clip_type=clip_type)
                return enhance_description_with_comfy_clip(
                    clip=clip_obj,
                    text=source_text,
                    category=el["category"],
                    name=el.get("name", ""),
                )

            expanded = await asyncio.to_thread(_run_expand)
            updated_el = el
            if save_to_element:
                el["description"] = expanded
                updated_el = storage.save_element(pid, el, code=el["code"])

            return web.json_response(
                {
                    "ok": True,
                    "original_text": source_text,
                    "expanded_text": expanded,
                    "element": updated_el,
                }
            )
        except FileNotFoundError as exc:
            return _error(str(exc), status=404)
        except Exception as exc:
            return _error(str(exc), status=400)

    @routes.get("/ros/api/projects/{project_id}/asset")
    async def api_get_asset(request):
        try:
            pid = request.match_info["project_id"]
            rel_path = request.query.get("path", "")
            prefer_thumb = request.query.get("thumb", "0") in ("1", "true", "yes")
            if not rel_path:
                return _error("Missing 'path' query parameter.")
            storage = get_storage()
            fp = storage.get_thumbnail_or_asset_path(pid, rel_path, prefer_thumb=prefer_thumb)
            if not fp.is_file():
                return _error("Asset not found.", status=404)
            ctype, _ = mimetypes.guess_type(str(fp))
            return web.FileResponse(path=fp, headers={"Content-Type": ctype or "application/octet-stream"})
        except ValueError as exc:
            return _error(str(exc), status=403)
        except FileNotFoundError as exc:
            return _error(str(exc), status=404)

    # ------------------------------------------------------------------
    # Import / Export (DAT-05)
    # ------------------------------------------------------------------
    @routes.get("/ros/api/projects/{project_id}/elements/{code}/export")
    async def api_export_element(request):
        try:
            pid = request.match_info["project_id"]
            code = request.match_info["code"].upper()
            fmt = request.query.get("format", "json").lower()
            storage = get_storage()
            if fmt == "zip":
                data = export_element_zip(storage, pid, code)
                return web.Response(
                    body=data,
                    content_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{code}.ros.zip"'},
                )
            data_obj = export_element_json(storage, pid, code)
            return web.Response(
                text=json.dumps(data_obj, indent=2, ensure_ascii=False) + "\n",
                content_type="application/json",
                headers={"Content-Disposition": f'attachment; filename="{code}.json"'},
            )
        except FileNotFoundError as exc:
            return _error(str(exc), status=404)
        except Exception as exc:
            return _error(str(exc), status=400)

    @routes.get("/ros/api/projects/{project_id}/export")
    async def api_export_project(request):
        try:
            pid = request.match_info["project_id"]
            storage = get_storage()
            meta = storage.get_project(pid)
            data = export_project_zip(storage, pid)
            fname = f"{meta['folder_id']}.ros-project.zip"
            return web.Response(
                body=data,
                content_type="application/zip",
                headers={"Content-Disposition": f'attachment; filename="{fname}"'},
            )
        except FileNotFoundError as exc:
            return _error(str(exc), status=404)
        except Exception as exc:
            return _error(str(exc), status=400)

    @routes.post("/ros/api/projects/{project_id}/import/element")
    async def api_import_element(request):
        try:
            pid = request.match_info["project_id"]
            policy = request.query.get("collision_policy", "renumber")
            storage = get_storage()
            ctype = request.content_type or ""

            if "multipart/" in ctype:
                reader = await request.multipart()
                raw_bytes = b""
                filename = ""
                while True:
                    field = await reader.next()
                    if field is None:
                        break
                    if field.name == "file":
                        filename = (field.filename or "").lower()
                        raw_bytes = await field.read()
                    elif field.name == "collision_policy":
                        policy = (await field.text()).strip() or policy

                if not raw_bytes:
                    return _error("No file provided for import.")
                if filename.endswith(".zip") or raw_bytes[:2] == b"PK":
                    report = import_element_zip(storage, pid, raw_bytes, collision_policy=policy)
                else:
                    payload = json.loads(raw_bytes.decode("utf-8"))
                    report = import_element_json(storage, pid, payload, collision_policy=policy)
            else:
                body = await request.json()
                if isinstance(body, dict) and "payload" in body:
                    policy = str(body.get("collision_policy") or policy)
                    payload = body["payload"]
                else:
                    payload = body
                report = import_element_json(storage, pid, payload, collision_policy=policy)

            return web.json_response({"ok": True, "report": report})
        except FileNotFoundError as exc:
            return _error(str(exc), status=404)
        except Exception as exc:
            return _error(str(exc), status=400)

    @routes.post("/ros/api/projects/import")
    async def api_import_project(request):
        try:
            policy = request.query.get("collision_policy", "renumber")
            reader = await request.multipart()
            raw_bytes = b""
            while True:
                field = await reader.next()
                if field is None:
                    break
                if field.name == "file":
                    raw_bytes = await field.read()
                elif field.name == "collision_policy":
                    policy = (await field.text()).strip() or policy

            if not raw_bytes:
                return _error("No .ros-project.zip file uploaded.")
            storage = get_storage()
            report = import_project_zip(storage, raw_bytes, collision_policy=policy)
            return web.json_response({"ok": True, "report": report})
        except Exception as exc:
            return _error(str(exc), status=400)

    _ROUTES_REGISTERED = True
    return True
