"""Unit tests for SYN-01 (semantic @/+ parser) and SYN-02 (model-agnostic resolver)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from core.parser import parse_prompt_mentions
from core.resolver import resolve_story_prompt
from core.storage import StoryStorage

TINY_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0"
    b"\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82"
)


class TestParserAndResolver(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.storage = StoryStorage(Path(self._tmp.name) / "projects")
        self.prj = self.storage.create_project("Story Test")
        pid = self.prj["folder_id"]

        self.storage.save_element(
            pid,
            {
                "category": "CHR",
                "alias": "aria",
                "name": "Aria Vance",
                "description": "Young detective in charcoal coat",
                "avoid": "cartoon look",
                "audio_notes": "soft footsteps",
            },
        )
        self.storage.add_reference_bytes(pid, "CHR-001", "face.png", TINY_PNG, role="face", caption="Portrait")

        self.storage.save_element(
            pid,
            {
                "category": "ENV",
                "alias": "alley",
                "name": "Rainy Alley",
                "description": "Wet cobblestones with neon reflections",
                "audio_notes": "heavy rain",
            },
        )
        self.storage.add_reference_bytes(pid, "ENV-001", "wide.png", TINY_PNG, role="environment")

        self.storage.save_element(
            pid,
            {
                "category": "LIT",
                "alias": "neon",
                "name": "Neon Rim Light",
                "description": "Teal backlight and warm amber fill",
            },
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_parser_ignores_email_and_cpp_parses_weights(self) -> None:
        prompt = "Write in C++ contact user@mail.com @CHR-001:0.85 walks in @alley +neon:1.2"
        mentions = parse_prompt_mentions(prompt)
        self.assertEqual(len(mentions), 3)
        self.assertEqual((mentions[0].prefix, mentions[0].token, mentions[0].weight), ("@", "CHR-001", 0.85))
        self.assertEqual((mentions[1].prefix, mentions[1].token, mentions[1].weight), ("@", "alley", 1.0))
        self.assertEqual((mentions[2].prefix, mentions[2].token, mentions[2].weight), ("+", "neon", 1.2))

    def test_resolver_compiles_entities_modifiers_and_diagnostics(self) -> None:
        pid = self.prj["folder_id"]
        prompt = "@aria meets @CHR-001 in @ENV-001 with @LIT-001 and +UNKNOWN-999"
        bundle = resolve_story_prompt(self.storage, pid, prompt, extra_audio_notes="distant thunder")

        self.assertEqual(bundle["bundle_type"], "ROS_STORY_BUNDLE")
        # Deduplicated CHR-001 (referenced by both @aria and @CHR-001) + ENV-001
        self.assertEqual([e["code"] for e in bundle["entities"]], ["CHR-001", "ENV-001"])
        # Cross-prefix @LIT-001 still resolved into modifiers, with warning diagnostic
        self.assertEqual([m["code"] for m in bundle["modifiers"]], ["LIT-001"])
        self.assertTrue(any("Cross-prefix" in d for d in bundle["diagnostics"]))
        self.assertTrue(any("UNKNOWN-999" in d for d in bundle["diagnostics"]))

        self.assertEqual(len(bundle["references"]), 2)
        self.assertIn("distant thunder", bundle["audio_notes"])
        self.assertIn("cartoon look", bundle["avoid_list"])

    def test_story_mode_firstframe_lastframe_order_and_nested_recursion(self) -> None:
        pid = self.prj["folder_id"]

        # Create OBJ referencing @aria (cycle test: OBJ -> CHR -> OBJ)
        self.storage.save_element(
            pid,
            {
                "category": "OBJ",
                "alias": "tren",
                "name": "Tren de Vapor",
                "description": "Viejo tren oxidado conducido por @aria.",
            },
        )
        self.storage.add_reference_bytes(pid, "OBJ-001", "train.png", TINY_PNG, role="prop")

        # Update CHR-001 to reference @tren (mutual cycle!)
        self.storage.save_element(
            pid,
            {
                "category": "CHR",
                "alias": "aria",
                "name": "Aria Vance",
                "description": "Detective que viaja en @tren con +neon.",
            },
            code="CHR-001",
        )
        self.storage.add_reference_bytes(pid, "CHR-001", "face.png", TINY_PNG, role="face")

        # Create Story KFR-001 referencing @aria and @alley, with firstframe & lastframe
        self.storage.save_element(
            pid,
            {
                "category": "KFR",
                "alias": "plano_01",
                "name": "Plano 01",
                "description": "@aria llega al @alley al amanecer",
            },
        )
        # Upload lastframe first, then firstframe -> firstframe MUST still come at index 0!
        self.storage.add_reference_bytes(pid, "KFR-001", "end.png", TINY_PNG, role="lastframe", replace_role=True)
        self.storage.add_reference_bytes(pid, "KFR-001", "start.png", TINY_PNG, role="firstframe", replace_role=True)

        bundle = resolve_story_prompt(
            self.storage,
            pid,
            prompt="ESTE PROMPT MANUAL SE IGNORA",
            story_mode="by_count",
            story_count=1,
        )
        self.assertTrue(bundle["manual_prompt_ignored"])
        self.assertNotIn("ESTE PROMPT MANUAL", bundle["raw_prompt"])
        # Nested resolution pulled in CHR-001, ENV-001, OBJ-001 (from CHR-001!), and LIT-001 (from CHR-001!) without infinite loop
        entity_codes = [e["code"] for e in bundle["entities"]]
        self.assertIn("CHR-001", entity_codes)
        self.assertIn("ENV-001", entity_codes)
        self.assertIn("OBJ-001", entity_codes)
        self.assertEqual([m["code"] for m in bundle["modifiers"]], ["LIT-001"])

        # firstframe and lastframe must be pinned strictly first in references order
        ref_roles = [(r["element_code"], r["role"], r.get("pinned_frame")) for r in bundle["references"]]
        self.assertEqual(ref_roles[0], ("KFR-001", "firstframe", 1))
        self.assertEqual(ref_roles[1], ("KFR-001", "lastframe", 2))


if __name__ == "__main__":
    unittest.main()
