"""Semantic prompt parser for '@' (entities) and '+' (modifiers) tokens (SYN-01)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List

# Matches @token, +token, @CHR-001:0.85, +lit_neon:1.2
# Negative lookbehind prevents false positives in emails (user@mail.com) or C++.
_MENTION_RE = re.compile(
    r"(?<![A-Za-z0-9_@+])([@+])([A-Za-z0-9][A-Za-z0-9_-]*)(?::([0-9]+(?:\.[0-9]+)?))?"
)


@dataclass(frozen=True)
class PromptMention:
    """Single parsed '@' or '+' reference token inside a user prompt."""

    prefix: str
    token: str
    weight: float
    raw: str
    start: int
    end: int

    def to_dict(self) -> dict:
        return {
            "prefix": self.prefix,
            "token": self.token,
            "weight": self.weight,
            "raw": self.raw,
            "start": self.start,
            "end": self.end,
        }


def parse_prompt_mentions(prompt: str) -> List[PromptMention]:
    """Extract all '@' and '+' mentions from a prompt in order of appearance."""
    if not prompt:
        return []
    mentions: List[PromptMention] = []
    for match in _MENTION_RE.finditer(prompt):
        prefix = match.group(1)
        token = match.group(2)
        weight_str = match.group(3)
        weight = 1.0
        if weight_str is not None:
            try:
                weight = round(max(0.05, min(2.0, float(weight_str))), 3)
            except ValueError:
                weight = 1.0
        mentions.append(
            PromptMention(
                prefix=prefix,
                token=token,
                weight=weight,
                raw=match.group(0),
                start=match.start(),
                end=match.end(),
            )
        )
    return mentions
