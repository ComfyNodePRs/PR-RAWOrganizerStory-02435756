"""Taxonomy definitions and code validators for RawOrganizerStory (Catalog 1)."""

from __future__ import annotations

import re
import unicodedata
from typing import Dict, Optional, Tuple

CATEGORIES: Tuple[Dict[str, str], ...] = (
    {"id": "CHR", "label": "Characters", "en_label": "Character", "prefix": "@", "group": "entity"},
    {"id": "ENV", "label": "Environments", "en_label": "Environment", "prefix": "@", "group": "entity"},
    {"id": "OBJ", "label": "Objects / Props", "en_label": "Object", "prefix": "@", "group": "entity"},
    {"id": "KFR", "label": "Story / Frames", "en_label": "Story Frame", "prefix": "@", "group": "entity"},
    {"id": "EXP", "label": "Expressions", "en_label": "Expression", "prefix": "+", "group": "modifier"},
    {"id": "LIT", "label": "Lighting", "en_label": "Lighting", "prefix": "+", "group": "modifier"},
    {"id": "ANM", "label": "Animation Style", "en_label": "Animation Style", "prefix": "+", "group": "modifier"},
    {"id": "MOV", "label": "Movement", "en_label": "Movement", "prefix": "+", "group": "modifier"},
    {"id": "FRM", "label": "Framing", "en_label": "Framing", "prefix": "+", "group": "modifier"},
    {"id": "STY", "label": "Visual Style", "en_label": "Visual Style", "prefix": "+", "group": "modifier"},
)

CATEGORY_MAP: Dict[str, Dict[str, str]] = {c["id"]: c for c in CATEGORIES}
CATEGORY_IDS: Tuple[str, ...] = tuple(c["id"] for c in CATEGORIES)
ENTITY_CATEGORIES: Tuple[str, ...] = tuple(c["id"] for c in CATEGORIES if c["prefix"] == "@")
MODIFIER_CATEGORIES: Tuple[str, ...] = tuple(c["id"] for c in CATEGORIES if c["prefix"] == "+")

PREFIX_TO_CATEGORIES: Dict[str, Tuple[str, ...]] = {
    "@": ENTITY_CATEGORIES,
    "+": MODIFIER_CATEGORIES,
}

CATEGORY_TO_PREFIX: Dict[str, str] = {c["id"]: c["prefix"] for c in CATEGORIES}

VALID_ROLES: Tuple[str, ...] = (
    "face",
    "full_body",
    "environment",
    "prop",
    "firstframe",
    "lastframe",
    "start_frame",
    "end_frame",
    "expression",
    "style",
    "lighting",
    "composition",
    "general",
)

DEFAULT_ROLE_BY_CATEGORY: Dict[str, str] = {
    "CHR": "face",
    "ENV": "environment",
    "OBJ": "prop",
    "KFR": "firstframe",
    "EXP": "expression",
    "LIT": "lighting",
    "ANM": "style",
    "MOV": "general",
    "FRM": "composition",
    "STY": "style",
}

FIRST_FRAME_ROLES: Tuple[str, ...] = ("firstframe", "start_frame")
LAST_FRAME_ROLES: Tuple[str, ...] = ("lastframe", "end_frame")

_CODE_RE = re.compile(r"^([A-Z]{3})-(\d{3,})$")
_PRJ_CODE_RE = re.compile(r"^PRJ-(\d{3,})$")


def validate_category(category: str) -> str:
    """Validate and normalize a category ID (e.g. 'chr' -> 'CHR')."""
    if not isinstance(category, str):
        raise ValueError(f"Invalid category type: {type(category).__name__}")
    norm = category.strip().upper()
    if norm not in CATEGORY_MAP:
        raise ValueError(f"Unknown category '{category}'. Valid categories: {', '.join(CATEGORY_IDS)}")
    return norm


def prefix_for_category(category: str) -> str:
    """Return '@' for physical entities or '+' for artistic/cinematic modifiers."""
    return CATEGORY_TO_PREFIX[validate_category(category)]


def format_code(category: str, number: int) -> str:
    """Format an element code such as CHR-001."""
    cat = validate_category(category)
    if number < 1:
        raise ValueError("Code number must be >= 1")
    return f"{cat}-{number:03d}"


def format_project_code(number: int) -> str:
    """Format a project code such as PRJ-001."""
    if number < 1:
        raise ValueError("Project number must be >= 1")
    return f"PRJ-{number:03d}"


def parse_code(code: str) -> Optional[Tuple[str, int]]:
    """Parse an element code like 'CHR-001' into ('CHR', 1) or return None."""
    if not isinstance(code, str):
        return None
    m = _CODE_RE.match(code.strip().upper())
    if not m:
        return None
    cat, num = m.group(1), int(m.group(2))
    if cat not in CATEGORY_MAP:
        return None
    return cat, num


def parse_project_code(code: str) -> Optional[int]:
    """Parse a project code like 'PRJ-001' into 1 or return None."""
    if not isinstance(code, str):
        return None
    m = _PRJ_CODE_RE.match(code.strip().upper())
    return int(m.group(1)) if m else None


def slugify(text: str, fallback: str = "item") -> str:
    """Convert arbitrary text to a safe lowercase ASCII slug."""
    if not text:
        return fallback
    norm = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode("ascii")
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "_", norm.lower()).strip("_")
    return cleaned[:48] or fallback


def sanitize_alias(alias: str, fallback: str = "element") -> str:
    """Normalize an element alias so it is safe after '@' or '+'."""
    if not alias:
        return fallback
    norm = unicodedata.normalize("NFKD", str(alias)).encode("ascii", "ignore").decode("ascii")
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "_", norm.lower()).strip("_-")
    return cleaned[:40] or fallback


def validate_role(role: Optional[str], category: Optional[str] = None) -> str:
    """Validate a visual reference role, defaulting sensibly by category."""
    if isinstance(role, str) and role.strip().lower() in VALID_ROLES:
        return role.strip().lower()
    if category and category.upper() in DEFAULT_ROLE_BY_CATEGORY:
        return DEFAULT_ROLE_BY_CATEGORY[category.upper()]
    return "general"
