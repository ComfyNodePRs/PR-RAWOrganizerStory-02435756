"""ComfyUI node exports for RawOrganizerStory (NOD-01, NOD-02, NOD-03)."""

from .llm_enhancer import ROS_LLMEnhancer
from .model_bridge import ROS_ModelBridge
from .story_hub import ROS_StoryHub

NODE_CLASS_MAPPINGS = {
    "ROS_StoryHub": ROS_StoryHub,
    "ROS_LLMEnhancer": ROS_LLMEnhancer,
    "ROS_ModelBridge": ROS_ModelBridge,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "ROS_StoryHub": "ROS Story Hub (@ / + & Raw Manager)",
    "ROS_LLMEnhancer": "ROS Local LLM Enhancer",
    "ROS_ModelBridge": "ROS Model Bridge (CLIP + Refs 1..9)",
}

__all__ = [
    "NODE_CLASS_MAPPINGS",
    "NODE_DISPLAY_NAME_MAPPINGS",
    "ROS_LLMEnhancer",
    "ROS_ModelBridge",
    "ROS_StoryHub",
]
