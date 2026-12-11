"""Shared filesystem paths and storage factory for RawOrganizerStory."""

from __future__ import annotations

from pathlib import Path

try:
    from ..core.storage import StoryStorage
except ImportError:
    from core.storage import StoryStorage

REPO_ROOT = Path(__file__).resolve().parent.parent
PROJECTS_DIR = REPO_ROOT / "projects"
PROFILES_DIR = REPO_ROOT / "profiles"
CACHE_DIR = REPO_ROOT / ".cache"
LLM_CACHE_FILE = CACHE_DIR / "llm_cache.json"


def get_storage() -> StoryStorage:
    """Return a StoryStorage bound to the repository's projects/ directory."""
    return StoryStorage(PROJECTS_DIR)
