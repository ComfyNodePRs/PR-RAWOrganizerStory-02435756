"""RawOrganizerStory — ComfyUI Story Bible & Local LLM Orchestrator Node Suite.

Exports:
  - NODE_CLASS_MAPPINGS (NOD-01 ROS_StoryHub, NOD-02 ROS_LLMEnhancer, NOD-03 ROS_ModelBridge)
  - NODE_DISPLAY_NAME_MAPPINGS
  - WEB_DIRECTORY = "./web/js" (UI-01 @/+ autocomplete & UI-02 Story Bible Manager)
"""

from __future__ import annotations

from .nodes import NODE_CLASS_MAPPINGS, NODE_DISPLAY_NAME_MAPPINGS

WEB_DIRECTORY = "./web/js"

# Register REST API routes when loaded inside a running ComfyUI PromptServer
try:
    from .server.routes import register_routes

    register_routes()
except Exception:
    # Safe fallback when imported outside ComfyUI (e.g. unit tests)
    pass

__all__ = [
    "NODE_CLASS_MAPPINGS",
    "NODE_DISPLAY_NAME_MAPPINGS",
    "WEB_DIRECTORY",
]
