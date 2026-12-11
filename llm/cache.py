"""Deterministic SHA-256 prompt cache on disk (LLM-03).

Avoids reloading local LLMs into VRAM whenever the prompt, referenced elements,
slot plan, and target profile have not changed between ComfyUI runs.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any, Dict, Optional


class PromptCache:
    """Lightweight JSON-backed LRU cache keyed by SHA-256 digest."""

    def __init__(self, cache_file: str | Path, max_entries: int = 500):
        self.cache_file = Path(cache_file).resolve()
        self.max_entries = max(10, int(max_entries))

    @staticmethod
    def compute_key(payload: Dict[str, Any]) -> str:
        canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def _load_all(self) -> Dict[str, Dict[str, Any]]:
        if not self.cache_file.is_file():
            return {}
        try:
            with self.cache_file.open("r", encoding="utf-8") as fh:
                data = json.load(fh)
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _save_all(self, entries: Dict[str, Dict[str, Any]]) -> None:
        self.cache_file.parent.mkdir(parents=True, exist_ok=True)
        # Evict oldest entries if over limit
        if len(entries) > self.max_entries:
            sorted_keys = sorted(
                entries.keys(),
                key=lambda k: float(entries[k].get("last_used", 0.0)),
                reverse=True,
            )
            entries = {k: entries[k] for k in sorted_keys[: self.max_entries]}

        tmp = self.cache_file.with_suffix(self.cache_file.suffix + ".tmp")
        with tmp.open("w", encoding="utf-8") as fh:
            json.dump(entries, fh, indent=2, ensure_ascii=False)
        os.replace(tmp, self.cache_file)

    def get(self, key: str) -> Optional[Dict[str, Any]]:
        entries = self._load_all()
        item = entries.get(key)
        if not isinstance(item, dict) or "value" not in item:
            return None
        return dict(item["value"])

    def set(self, key: str, value: Dict[str, Any]) -> None:
        entries = self._load_all()
        entries[key] = {
            "last_used": time.time(),
            "value": value,
        }
        self._save_all(entries)

    def clear(self) -> None:
        if self.cache_file.is_file():
            self.cache_file.unlink()
