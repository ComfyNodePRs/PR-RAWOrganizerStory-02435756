"""End-to-end integration tests for the 3 ComfyUI nodes (NOD-01, NOD-02, NOD-03) and package loading."""

from __future__ import annotations

import importlib
import sys
import unittest
from pathlib import Path

from nodes import NODE_CLASS_MAPPINGS, NODE_DISPLAY_NAME_MAPPINGS, ROS_LLMEnhancer, ROS_ModelBridge, ROS_StoryHub

REPO_ROOT = Path(__file__).resolve().parent.parent


class _DummyScheduledClip:
    def tokenize(self, text: str):
        return {"tokens": text}

    def encode_from_tokens_scheduled(self, tokens):
        return [["SCHED_COND", {"text": tokens["tokens"]}]]


class TestComfyUINodes(unittest.TestCase):
    def test_package_mode_import_and_exports(self) -> None:
        parent = str(REPO_ROOT.parent)
        added = False
        if parent not in sys.path:
            sys.path.insert(0, parent)
            added = True
        try:
            pkg = importlib.import_module(REPO_ROOT.name)
            self.assertEqual(pkg.WEB_DIRECTORY, "./web/js")
            self.assertEqual(
                set(pkg.NODE_CLASS_MAPPINGS.keys()),
                {"ROS_StoryHub", "ROS_LLMEnhancer", "ROS_ModelBridge"},
            )
            self.assertEqual(
                set(pkg.NODE_DISPLAY_NAME_MAPPINGS.keys()),
                set(pkg.NODE_CLASS_MAPPINGS.keys()),
            )
        finally:
            if added:
                sys.path.remove(parent)

    def test_node_contracts_consistent(self) -> None:
        for name, cls in NODE_CLASS_MAPPINGS.items():
            self.assertIn(name, NODE_DISPLAY_NAME_MAPPINGS)
            inputs = cls.INPUT_TYPES()
            self.assertIn("required", inputs)
            self.assertEqual(len(cls.RETURN_TYPES), len(cls.RETURN_NAMES))
            self.assertTrue(hasattr(cls, cls.FUNCTION))

    def test_three_node_end_to_end_pipeline_on_demo_project(self) -> None:
        hub = ROS_StoryHub()
        enhancer = ROS_LLMEnhancer()
        bridge = ROS_ModelBridge()

        # Validate dynamic VALIDATE_INPUTS
        self.assertIs(ROS_StoryHub.VALIDATE_INPUTS("PRJ-001_demo"), True)
        self.assertIsInstance(ROS_StoryHub.VALIDATE_INPUTS("NON_EXISTENT_999"), str)
        self.assertIs(ROS_LLMEnhancer.VALIDATE_INPUTS("minimax_h3_r2v"), True)
        self.assertIs(ROS_LLMEnhancer.VALIDATE_INPUTS("minimax_h3_r2v", "comfy_clip_llm", ""), True)
        self.assertIsInstance(ROS_LLMEnhancer.VALIDATE_INPUTS("nonexistent_profile"), str)

        # NOD-01 -> NOD-02 -> NOD-03 (clean 5 outputs on NOD-01, story_mode='off' uses manual prompt)
        dummy_clip = _DummyScheduledClip()
        prompt = "@aria walks slowly through @callejon_lluvia holding @reloj_laton +plano_medio_35mm +dolly_lateral +neon_contraluz +hibrido_pictorico +noir_35mm"
        story_bundle, preview_batch, expanded_text, diagnostics, out_clip = hub.run(
            project_id="PRJ-001_demo",
            prompt=prompt,
            max_refs=9,
            refs_per_element=1,
            clip=dummy_clip,
            extra_audio_notes="distant siren",
            story_mode="off",
            story_count=1,
        )
        self.assertIs(out_clip, dummy_clip)
        self.assertFalse(story_bundle["manual_prompt_ignored"])
        self.assertEqual(diagnostics, "OK")
        self.assertEqual(len(story_bundle["entities"]), 3)
        self.assertEqual(len(story_bundle["modifiers"]), 5)
        self.assertIn("Aria Vance", expanded_text)

        # Story mode by_count ignores manual prompt and centers on KFR-001
        story_b2, _, expanded2, diag2, _ = hub.run(
            project_id="PRJ-001_demo",
            prompt="MANUAL PROMPT MUST BE IGNORED",
            max_refs=9,
            refs_per_element=1,
            clip=dummy_clip,
            story_mode="by_count",
            story_count=1,
        )
        self.assertTrue(story_b2["manual_prompt_ignored"])
        self.assertEqual(story_b2["active_story"]["code"], "KFR-001")
        self.assertNotIn("MANUAL PROMPT MUST BE IGNORED", expanded2)
        self.assertIn("KFR-001", expanded2)

        # IS_CHANGED returns stable hash for identical inputs
        h1 = ROS_StoryHub.IS_CHANGED("PRJ-001_demo", prompt, 9, 1, dummy_clip, "distant siren", "by_count", 1)
        h2 = ROS_StoryHub.IS_CHANGED("PRJ-001_demo", prompt, 9, 1, dummy_clip, "distant siren", "by_count", 1)
        self.assertEqual(h1, h2)

        enhanced_bundle, pos, neg, slot_map, debug_json = enhancer.run(
            story_bundle=story_bundle,
            target_profile="minimax_h3_r2v",
            engine="bypass_template",
            use_cache=False,
        )
        self.assertIn("[subject_definitions]", pos)
        self.assertIn("[detailed_description]", pos)
        self.assertIn("[overall_soundscape]", pos)
        self.assertIn("distant siren", pos)
        self.assertEqual(neg, "")

        bridge_out = bridge.run(bundle=enhanced_bundle, clip=_DummyScheduledClip())
        self.assertEqual(len(bridge_out), 15)
        self.assertEqual(bridge_out[0], pos)
        self.assertEqual(bridge_out[2][0][0], "SCHED_COND")

        # Direct skip NOD-01 -> NOD-03 also works seamlessly
        direct_out = bridge.run(bundle=story_bundle, clip=None)
        self.assertEqual(len(direct_out), 15)
        self.assertIn("Aria Vance", direct_out[0])
        self.assertIsNone(direct_out[2])


if __name__ == "__main__":
    unittest.main()
