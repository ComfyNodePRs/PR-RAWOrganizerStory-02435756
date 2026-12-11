"""Runtime registry and safe background execution context for ComfyUI CLIP instances."""

from __future__ import annotations

from contextlib import contextmanager
from typing import Any, Iterator, Optional

_ACTIVE_CLIP: Any = None
_ACTIVE_CLIP_META: dict[str, str] = {}


@contextmanager
def comfy_background_context() -> Iterator[None]:
    """Safely guard ComfyUI's PromptServer & ProgressBar hooks during HTTP API calls.

    When invoking CLIPLoader or clip.generate() from a REST route (e.g. Story Raw Manager's
    '🔍 Analizar' button) before any workflow prompt has run, ComfyUI's global progress hook
    may access `PromptServer.instance.last_prompt_id` / `last_node_id`, raising AttributeError.
    """
    server_inst = None
    added_attrs: list[str] = []
    prev_hook = None
    hook_swapped = False
    comfy_utils = None

    try:
        from server import PromptServer  # type: ignore

        server_inst = getattr(PromptServer, "instance", None)
        if server_inst is not None:
            for attr in ("last_prompt_id", "last_node_id", "client_id"):
                if not hasattr(server_inst, attr):
                    setattr(server_inst, attr, None)
                    added_attrs.append(attr)
    except Exception:
        pass

    try:
        import comfy.utils as _cu  # type: ignore

        comfy_utils = _cu
        prev_hook = getattr(_cu, "PROGRESS_BAR_HOOK", None)
        if callable(prev_hook):
            def _safe_hook(*args: Any, **kwargs: Any) -> Any:
                try:
                    return prev_hook(*args, **kwargs)
                except Exception:
                    return None

            _cu.set_progress_bar_global_hook(_safe_hook)
            hook_swapped = True
    except Exception:
        pass

    try:
        yield
    finally:
        if hook_swapped and comfy_utils is not None:
            try:
                comfy_utils.set_progress_bar_global_hook(prev_hook)
            except Exception:
                pass
        if server_inst is not None:
            for attr in added_attrs:
                try:
                    delattr(server_inst, attr)
                except Exception:
                    pass


def register_active_clip(clip: Any, clip_name: str = "", clip_type: str = "") -> None:
    """Remember the latest ComfyUI CLIP passed through ROS_StoryHub or ROS_LLMEnhancer."""
    global _ACTIVE_CLIP, _ACTIVE_CLIP_META
    if clip is None:
        return
    _ACTIVE_CLIP = clip
    if clip_name or clip_type:
        _ACTIVE_CLIP_META = {"clip_name": clip_name, "clip_type": clip_type}


def get_active_clip() -> Any:
    """Return the currently registered ComfyUI CLIP instance, or None."""
    return _ACTIVE_CLIP


def clear_active_clip() -> None:
    """Clear the cached CLIP reference (used in tests)."""
    global _ACTIVE_CLIP, _ACTIVE_CLIP_META
    _ACTIVE_CLIP = None
    _ACTIVE_CLIP_META = {}


def get_or_load_clip(clip_name: Optional[str] = None, clip_type: Optional[str] = None) -> Any:
    """Return an active ComfyUI CLIP, auto-loading via ComfyUI's CLIPLoader if clip_name is provided."""
    cname = (clip_name or "").strip()
    ctype = (clip_type or "stable_diffusion").strip()

    if _ACTIVE_CLIP is not None:
        if not cname or not _ACTIVE_CLIP_META.get("clip_name") or _ACTIVE_CLIP_META.get("clip_name") == cname:
            return _ACTIVE_CLIP

    if not cname:
        if _ACTIVE_CLIP is not None:
            return _ACTIVE_CLIP
        raise ValueError(
            "No CLIP is connected or loaded in ROS Story Hub. "
            "Connect a Load CLIP node (e.g., qwen3.5_9b_w4a8_gptq.safetensors) to the 'clip' input of ROS Story Hub."
        )

    # Try ComfyUI's native CLIPLoader to load the exact model connected on the canvas
    try:
        import nodes as comfy_nodes  # type: ignore

        with comfy_background_context():
            loader = comfy_nodes.CLIPLoader()
            loaded = loader.load_clip(clip_name=cname, type=ctype)
        clip_obj = loaded[0] if isinstance(loaded, (tuple, list)) else loaded
        register_active_clip(clip_obj, clip_name=cname, clip_type=ctype)
        return clip_obj
    except Exception as exc:
        if _ACTIVE_CLIP is not None:
            return _ACTIVE_CLIP
        raise RuntimeError(
            f"Could not automatically load CLIP '{cname}' (type='{ctype}'): {exc}. "
            "Run the workflow once with Load CLIP connected to ROS Story Hub and try again."
        ) from exc
