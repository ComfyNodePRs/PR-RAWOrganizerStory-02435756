"""Unit tests for LLM-01..03 (dual-treatment profiles, cache, local enhancer) and NOD-03 bridge."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from core.clip_registry import clear_active_clip, get_active_clip, register_active_clip
from core.image_utils import compute_slot_dimensions
from core.resolver import resolve_story_prompt
from core.storage import StoryStorage
from llm.enhancer import enhance_story_bundle, parse_llm_json_response
from llm.local_loader import analyze_image_with_comfy_clip, enhance_description_with_comfy_clip
from llm.profiles import ProfileRegistry
from nodes.model_bridge import execute_model_bridge

PROFILES_DIR = Path(__file__).resolve().parent.parent / "profiles"

TINY_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0"
    b"\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82"
)


class _DummyClip:
    def tokenize(self, text: str):
        return {"text": text}

    def encode_from_tokens(self, tokens, return_pooled=True):
        return f"COND({tokens['text']})", f"POOL({tokens['text']})"


class _DummyGenerativeClip:
    """Mimics ComfyUI's Load CLIP with Qwen3.5 (clip.tokenize + clip.generate + clip.decode)."""

    def __init__(self) -> None:
        self.last_tokenize = None
        self.last_generate = None

    def tokenize(self, text: str, llama_template: str = "", thinking: bool = False):
        self.last_tokenize = {"text": text, "llama_template": llama_template, "thinking": thinking}
        return {"ids": [1, 2, 3], "template": llama_template}

    def generate(self, tokens, do_sample=False, max_length=512, temperature=0.35, seed=0):
        self.last_generate = {
            "do_sample": do_sample,
            "max_length": max_length,
            "temperature": temperature,
            "seed": seed,
        }
        return [101, 102]

    def decode(self, ids):
        return '<think>reasoning...</think>\n{"positive": "[subject_definitions]\\n<Picture 1> Aria\\n\\n[detailed_description]\\n[Shot 1] Aria walks.", "negative": ""}'


class TestEnhancerAndBridge(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_root = Path(self._tmp.name)
        self.storage = StoryStorage(self.tmp_root / "projects")
        self.cache_file = self.tmp_root / ".cache" / "llm_cache.json"

        prj = self.storage.create_project("MiniMax H3 Test")
        self.pid = prj["folder_id"]

        self.storage.save_element(
            self.pid,
            {
                "category": "STY",
                "alias": "noir",
                "name": "Noir 35mm",
                "description": "35mm film grain, petrol blue and warm ochre",
            },
        )
        self.storage.add_reference_bytes(self.pid, "STY-001", "style.png", TINY_PNG, role="style")

        self.storage.save_element(
            self.pid,
            {
                "category": "CHR",
                "alias": "aria",
                "name": "Aria Vance",
                "description": "Young woman in charcoal coat",
                "avoid": "cartoonish",
                "audio_notes": "steady footsteps",
            },
        )
        self.storage.add_reference_bytes(self.pid, "CHR-001", "face.png", TINY_PNG, role="face")

        self.storage.save_element(
            self.pid,
            {
                "category": "ENV",
                "alias": "alley",
                "name": "Neon Alley",
                "description": "Rain-slicked cyberpunk alley",
                "audio_notes": "heavy rain",
            },
        )
        self.storage.add_reference_bytes(self.pid, "ENV-001", "env.png", TINY_PNG, role="environment")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_all_profiles_have_dual_treatment(self) -> None:
        reg = ProfileRegistry(PROFILES_DIR)
        ids = reg.list_profile_ids()
        self.assertIn("minimax_h3_r2v", ids)
        self.assertEqual(ids[0], "minimax_h3_r2v")  # Flagship profile first
        for pid in ids:
            p = reg.get_profile(pid)
            self.assertIn("text_treatment", p)
            self.assertIn("image_treatment", p)
            self.assertGreaterEqual(p["image_treatment"]["max_slots"], 1)

    def test_minimax_h3_r2v_prompt_order_and_picture_tags(self) -> None:
        # User mentions +STY-001 first, then @ENV-001, then @CHR-001.
        # Default slot_order_mode='prompt_order' preserves exact prompt order:
        # STY -> <Picture 1>, ENV -> <Picture 2>, CHR -> <Picture 3>.
        bundle = resolve_story_prompt(
            self.storage,
            self.pid,
            "+STY-001 scene in @ENV-001 with @CHR-001 walking forward",
        )
        enhanced = enhance_story_bundle(
            story_bundle=bundle,
            profile_id="minimax_h3_r2v",
            profiles_dir=PROFILES_DIR,
            cache_file=self.cache_file,
            engine="bypass_template",
        )

        slot_codes = [s["element_code"] for s in enhanced["slot_plan"]]
        slot_tags = [s["tag"] for s in enhanced["slot_plan"]]
        self.assertEqual(slot_codes, ["STY-001", "ENV-001", "CHR-001"])
        self.assertEqual(slot_tags, ["<Picture 1>", "<Picture 2>", "<Picture 3>"])

        pos = enhanced["positive_prompt"]
        self.assertIn("[subject_definitions]", pos)
        self.assertIn("[detailed_description]", pos)
        self.assertIn("[overall_soundscape]", pos)
        self.assertIn("[non_diegetic_music]", pos)
        self.assertIn("<Picture 1>", pos)
        self.assertIn("<Picture 2>", pos)
        self.assertIn("<Picture 3>", pos)
        self.assertEqual(enhanced["negative_prompt"], "")

    def test_slot_order_modes_prompt_depth_pinned_and_category_priority(self) -> None:
        from llm.profiles import normalize_profile, plan_image_slots

        # Create OBJ referencing @CHR-001 (nested depth=1) and KFR with firstframe/lastframe
        self.storage.save_element(
            self.pid,
            {
                "category": "OBJ",
                "alias": "watch",
                "name": "Brass Watch",
                "description": "Engraved watch carried by @CHR-001",
            },
        )
        self.storage.add_reference_bytes(self.pid, "OBJ-001", "obj.png", TINY_PNG, role="prop")

        # Prompt mentions @OBJ-001 first, then +STY-001 directly (depth=0);
        # @CHR-001 is nested inside @OBJ-001 (depth=1), so direct depth=0 comes before depth=1.
        bundle = resolve_story_prompt(
            self.storage,
            self.pid,
            "@OBJ-001 under +STY-001",
        )
        reg = ProfileRegistry(PROFILES_DIR)
        base_profile = reg.get_profile("minimax_h3_r2v")
        slots_prompt = plan_image_slots(bundle, base_profile)
        self.assertEqual([s["element_code"] for s in slots_prompt], ["OBJ-001", "STY-001", "CHR-001"])

        # Switching to category_priority uses profile.image_treatment.priority_order
        cat_profile = normalize_profile(
            {
                **base_profile,
                "image_treatment": {**base_profile["image_treatment"], "slot_order_mode": "category_priority"},
            },
            "minimax_h3_r2v",
        )
        slots_cat = plan_image_slots(bundle, cat_profile)
        self.assertEqual([s["element_code"] for s in slots_cat], ["CHR-001", "OBJ-001", "STY-001"])

        # Story mode: firstframe & lastframe stay pinned to slots 1 & 2 even with prompt_order
        self.storage.save_element(
            self.pid,
            {
                "category": "KFR",
                "alias": "scene_01",
                "name": "Scene 01",
                "description": "+STY-001 @ENV-001 @CHR-001",
            },
        )
        self.storage.add_reference_bytes(self.pid, "KFR-001", "last.png", TINY_PNG, role="lastframe", replace_role=True)
        self.storage.add_reference_bytes(self.pid, "KFR-001", "first.png", TINY_PNG, role="firstframe", replace_role=True)

        story_bundle = resolve_story_prompt(
            self.storage,
            self.pid,
            prompt="ignored",
            story_mode="by_count",
            story_count=1,
        )
        story_slots = plan_image_slots(story_bundle, base_profile)
        self.assertEqual(
            [(s["element_code"], s["role"]) for s in story_slots[:5]],
            [
                ("KFR-001", "firstframe"),
                ("KFR-001", "lastframe"),
                ("STY-001", "style"),
                ("ENV-001", "environment"),
                ("CHR-001", "face"),
            ],
        )

    def test_priority_hierarchy_llm_messages_and_bypass_ordering(self) -> None:
        from llm.profiles import build_llm_messages, build_priority_hierarchy, normalize_profile, plan_image_slots

        # Explicit :weight lifts @ENV-001:1.4 above @CHR-001 (1.0) and +STY-001 (1.0),
        # while direct depth=0 still beats nested depth=1.
        self.storage.save_element(
            self.pid,
            {
                "category": "OBJ",
                "alias": "lantern",
                "name": "Brass Lantern",
                "description": "Old lantern held by @CHR-001",
            },
        )
        bundle = resolve_story_prompt(
            self.storage,
            self.pid,
            "+STY-001 in @OBJ-001 and @ENV-001:1.4",
        )
        reg = ProfileRegistry(PROFILES_DIR)
        prof = reg.get_profile("minimax_h3_r2v")
        slots = plan_image_slots(bundle, prof)

        hierarchy = build_priority_hierarchy(bundle, slot_plan=slots)
        # Depth=0 sorted by -weight then appearance order: ENV-001 (1.4), STY-001 (1.0), OBJ-001 (1.0);
        # then depth=1 nested CHR-001 (1.0).
        self.assertEqual([h["code"] for h in hierarchy], ["ENV-001", "STY-001", "OBJ-001", "CHR-001"])
        self.assertEqual([h["prominence"] for h in hierarchy], ["primary", "primary", "secondary", "secondary"])
        self.assertEqual(hierarchy[0]["role_scope"], "setting/architecture/atmosphere")
        self.assertEqual(hierarchy[1]["role_scope"], "palette/medium/art_style")

        sys_prompt, user_prompt = build_llm_messages(bundle, prof, slots)
        self.assertIn("Hierarchy, Domain Authority & Conflict Resolution Rules", sys_prompt)
        self.assertIn("Visual Style (+STY)", sys_prompt)
        self.assertIn("Framing & Composition (+FRM)", sys_prompt)
        payload = json.loads(user_prompt.split("\n\n", 1)[1])
        self.assertEqual([h["code"] for h in payload["priority_hierarchy"]], ["ENV-001", "STY-001", "OBJ-001", "CHR-001"])
        self.assertEqual(payload["domain_authorities"]["visual_style"]["code"], "STY-001")
        self.assertEqual([e["code"] for e in payload["entities"]], ["ENV-001", "OBJ-001", "CHR-001"])

        # Dedicated +STY and +FRM always register as domain_authorities even when placed at the end of the prompt
        self.storage.save_element(
            self.pid,
            {
                "category": "FRM",
                "alias": "picado",
                "name": "High Angle Close-up",
                "description": "High-angle close-up on 50mm lens",
            },
        )
        bundle_end_mods = resolve_story_prompt(
            self.storage,
            self.pid,
            "@CHR-001 in @ENV-001 +STY-001 +FRM-001",
        )
        _, user_prompt_end = build_llm_messages(bundle_end_mods, prof, plan_image_slots(bundle_end_mods, prof))
        payload_end = json.loads(user_prompt_end.split("\n\n", 1)[1])
        self.assertEqual(payload_end["domain_authorities"]["visual_style"]["code"], "STY-001")
        self.assertEqual(payload_end["domain_authorities"]["framing_composition"]["code"], "FRM-001")

        # conflict_resolution='none' omits the automatic override rules block
        no_conflict_prof = normalize_profile(
            {**prof, "text_treatment": {**prof["text_treatment"], "conflict_resolution": "none"}},
            "minimax_h3_r2v",
        )
        sys_no_rules, _ = build_llm_messages(bundle, no_conflict_prof, slots)
        self.assertNotIn("Hierarchy, Domain Authority & Conflict Resolution Rules", sys_no_rules)

        # bypass_template orders descriptions according to priority_hierarchy in structured & natural formats
        bypass_h3 = enhance_story_bundle(
            story_bundle=bundle,
            profile_id="minimax_h3_r2v",
            profiles_dir=PROFILES_DIR,
            cache_file=self.cache_file,
            engine="bypass_template",
            use_cache=False,
        )
        pos_h3 = bypass_h3["positive_prompt"]
        self.assertLess(pos_h3.index("Neon Alley:"), pos_h3.index("35mm film grain"))
        self.assertLess(pos_h3.index("35mm film grain"), pos_h3.index("Brass Lantern:"))
        self.assertLess(pos_h3.index("Brass Lantern:"), pos_h3.index("Aria Vance:"))

        bypass_flux = enhance_story_bundle(
            story_bundle=bundle,
            profile_id="flux",
            profiles_dir=PROFILES_DIR,
            cache_file=self.cache_file,
            engine="bypass_template",
            use_cache=False,
        )
        pos_flux = bypass_flux["positive_prompt"]
        self.assertLess(pos_flux.index("Neon Alley —"), pos_flux.index("35mm film grain"))

    def test_sdxl_profile_produces_negative_prompt(self) -> None:
        bundle = resolve_story_prompt(self.storage, self.pid, "@CHR-001 in @ENV-001 +STY-001")
        enhanced = enhance_story_bundle(
            story_bundle=bundle,
            profile_id="sdxl",
            profiles_dir=PROFILES_DIR,
            cache_file=self.cache_file,
            engine="bypass_template",
        )
        self.assertIn("cartoonish", enhanced["negative_prompt"])
        self.assertNotIn("<Picture 1>", enhanced["positive_prompt"])

    def test_local_llm_runner_and_deterministic_cache(self) -> None:
        bundle = resolve_story_prompt(self.storage, self.pid, "@CHR-001 in @ENV-001")
        call_count = {"n": 0}

        def fake_local_llm(sys_prompt: str, user_prompt: str) -> str:
            call_count["n"] += 1
            self.assertIn("<Picture 1>", user_prompt)
            return '```json\n{"positive": "[subject_definitions]\\n<Picture 1> Aria", "negative": ""}\n```'

        res1 = enhance_story_bundle(
            story_bundle=bundle,
            profile_id="minimax_h3_r2v",
            profiles_dir=PROFILES_DIR,
            cache_file=self.cache_file,
            engine="transformers_local",
            local_model="mock-qwen",
            use_cache=True,
            local_runner=fake_local_llm,
        )
        self.assertFalse(res1["cache_hit"])
        self.assertEqual(call_count["n"], 1)
        self.assertIn("<Picture 1> Aria", res1["positive_prompt"])

        # Second identical call hits SHA-256 cache without invoking LLM
        res2 = enhance_story_bundle(
            story_bundle=bundle,
            profile_id="minimax_h3_r2v",
            profiles_dir=PROFILES_DIR,
            cache_file=self.cache_file,
            engine="transformers_local",
            local_model="mock-qwen",
            use_cache=True,
            local_runner=fake_local_llm,
        )
        self.assertTrue(res2["cache_hit"])
        self.assertEqual(call_count["n"], 1)

    def test_slot_dimensions_multiple_of_32(self) -> None:
        w, h = compute_slot_dimensions(1920, 1080, strategy="match_max_edge", max_edge=1344, multiple_of=32)
        self.assertEqual(w % 32, 0)
        self.assertEqual(h % 32, 0)
        self.assertLessEqual(max(w, h), 1344)

    def test_parse_llm_json_fallback_and_think_stripping(self) -> None:
        pos, neg = parse_llm_json_response("Plain prompt without JSON braces", supports_negative=True)
        self.assertEqual(pos, "Plain prompt without JSON braces")
        self.assertEqual(neg, "")

        # Qwen3/3.5 thinking block containing braces before actual JSON
        qwen_out = '<think>Let me map {CHR-001} carefully.</think>\n{"positive": "Cinematic shot of Aria", "negative": "blur"}'
        pos2, neg2 = parse_llm_json_response(qwen_out, supports_negative=True)
        self.assertEqual(pos2, "Cinematic shot of Aria")
        self.assertEqual(neg2, "blur")

        # Orphan closing </think> + unescaped literal newlines inside JSON string (common in Qwen3.5 MiniMax blocks)
        multiline_out = 'internal draft...</think>\n{"positive": "[subject_definitions]\n<Picture 1> Aria\n\n[detailed_description]\n[Shot 1] Aria walks.", "negative": ""}'
        pos3, neg3 = parse_llm_json_response(multiline_out, supports_negative=False)
        self.assertIn("[subject_definitions]", pos3)
        self.assertIn("<Picture 1> Aria", pos3)
        self.assertEqual(neg3, "")

        # Truncated JSON fallback when max_new_tokens cuts off closing brace
        trunc_out = '{"positive": "Rewritten Flux prompt with 35mm lens", "negative": "lowres'
        pos4, neg4 = parse_llm_json_response(trunc_out, supports_negative=True)
        self.assertEqual(pos4, "Rewritten Flux prompt with 35mm lens")
        self.assertEqual(neg4, "")

    def test_minimax_h3_image_and_ideogram_4_profiles(self) -> None:
        bundle = resolve_story_prompt(self.storage, self.pid, "@CHR-001 in @ENV-001 +STY-001")

        h3_img = enhance_story_bundle(
            story_bundle=bundle,
            profile_id="minimax_h3_image",
            profiles_dir=PROFILES_DIR,
            cache_file=self.cache_file,
            engine="bypass_template",
        )
        self.assertEqual(h3_img["slot_plan"][0]["tag"], "reference image 1")
        self.assertIn("reference image 1", h3_img["positive_prompt"])
        self.assertEqual(h3_img["negative_prompt"], "")

        ideo = enhance_story_bundle(
            story_bundle=bundle,
            profile_id="ideogram_4",
            profiles_dir=PROFILES_DIR,
            cache_file=self.cache_file,
            engine="bypass_template",
        )
        self.assertEqual(ideo["image_treatment"]["max_slots"], 4)
        self.assertEqual(ideo["image_treatment"]["slot_order_mode"], "prompt_order")
        self.assertEqual(ideo["slot_plan"][0]["element_code"], "CHR-001")
        self.assertEqual(ideo["slot_plan"][1]["element_code"], "ENV-001")
        self.assertEqual(ideo["slot_plan"][2]["element_code"], "STY-001")
        self.assertEqual(ideo["negative_prompt"], "")

    def test_comfy_clip_llm_generate_text_and_system_prompt(self) -> None:
        bundle = resolve_story_prompt(self.storage, self.pid, "@CHR-001 in @ENV-001")
        gen_clip = _DummyGenerativeClip()

        res = enhance_story_bundle(
            story_bundle=bundle,
            profile_id="minimax_h3_r2v",
            profiles_dir=PROFILES_DIR,
            cache_file=self.cache_file,
            engine="comfy_clip_llm",
            llm_clip=gen_clip,
            system_prompt="CUSTOM SYSTEM PROMPT FOR MINIMAX H3",
            temperature=0.3,
            max_new_tokens=512,
            seed=42,
            use_cache=False,
        )
        self.assertIn("CUSTOM SYSTEM PROMPT FOR MINIMAX H3", gen_clip.last_tokenize["llama_template"])
        self.assertFalse(gen_clip.last_tokenize["thinking"])
        self.assertEqual(gen_clip.last_generate["seed"], 42)
        self.assertEqual(gen_clip.last_generate["max_length"], 512)
        self.assertIn("<Picture 1> Aria", res["positive_prompt"])
        self.assertNotIn("<think>", res["positive_prompt"])

        # Mimic real ComfyUI comfy.sd.CLIP signature: tokenize(self, text, return_word_ids=False, **kwargs)
        # where llama_template is accepted via **kwargs (NOT named explicitly in signature) and formatted via .format(text).
        class _ComfyVarKwClip:
            def __init__(self) -> None:
                self.seen_tpl = ""
                self.seen_text = ""

            def tokenize(self, text: str, return_word_ids: bool = False, **kwargs):
                tpl = kwargs.get("llama_template", "")
                self.seen_tpl = tpl
                self.seen_text = tpl.format(text) if tpl else text
                return {"ids": [1, 2]}

            def generate(self, tokens, do_sample=True, max_length=256, temperature=1.0, top_k=64, top_p=0.95, repetition_penalty=1.05, seed=0):
                return [10]

            def decode(self, ids):
                return '{"positive": "Reinterpreted Flux natural prose for Aria.", "negative": ""}'

        real_like = _ComfyVarKwClip()
        res_real = enhance_story_bundle(
            story_bundle=bundle,
            profile_id="flux",
            profiles_dir=PROFILES_DIR,
            cache_file=self.cache_file,
            engine="comfy_clip_llm",
            llm_clip=real_like,
            system_prompt='Return JSON {"positive": "...", "negative": "..."} for FLUX.',
            use_cache=False,
        )
        self.assertIn("<|im_start|>system", real_like.seen_tpl)
        self.assertIn("CRITICAL PROMPT REFACTORING RULE", real_like.seen_tpl)
        self.assertIn("REINTERPRET AND REWRITE", real_like.seen_text)
        self.assertEqual(res_real["positive_prompt"], "Reinterpreted Flux natural prose for Aria.")
        self.assertTrue(res_real["llm_invoked"])

        # Inner ComfyUI tokenizer that accepts system_prompt (not llama_template) via **kwargs
        class _InnerSysTokenizer:
            def tokenize_with_weights(self, text: str, return_word_ids: bool = False, system_prompt: str = ""):
                return {"text": text, "system_prompt": system_prompt}

        class _ComfySysPromptClip:
            def __init__(self) -> None:
                self.tokenizer = _InnerSysTokenizer()
                self.seen_sys = ""

            def tokenize(self, text: str, return_word_ids: bool = False, **kwargs):
                self.seen_sys = kwargs.get("system_prompt", "")
                return self.tokenizer.tokenize_with_weights(text, return_word_ids, system_prompt=self.seen_sys)

            def generate(self, tokens, **kwargs):
                return [10]

            def decode(self, ids):
                return '{"positive": "Refactored via system_prompt kwarg.", "negative": ""}'

        sys_clip = _ComfySysPromptClip()
        res_sys = enhance_story_bundle(
            story_bundle=bundle,
            profile_id="flux",
            profiles_dir=PROFILES_DIR,
            cache_file=self.cache_file,
            engine="comfy_clip_llm",
            llm_clip=sys_clip,
            use_cache=False,
        )
        self.assertIn("CRITICAL PROMPT REFACTORING RULE", sys_clip.seen_sys)
        self.assertEqual(res_sys["positive_prompt"], "Refactored via system_prompt kwarg.")

        # Missing llm_clip raises a clear error
        with self.assertRaises(ValueError):
            enhance_story_bundle(
                story_bundle=bundle,
                profile_id="minimax_h3_r2v",
                profiles_dir=PROFILES_DIR,
                cache_file=self.cache_file,
                engine="comfy_clip_llm",
                llm_clip=None,
                use_cache=False,
            )

        # Non-generative CLIP raises a clear error
        with self.assertRaises(RuntimeError):
            enhance_story_bundle(
                story_bundle=bundle,
                profile_id="minimax_h3_r2v",
                profiles_dir=PROFILES_DIR,
                cache_file=self.cache_file,
                engine="comfy_clip_llm",
                llm_clip=_DummyClip(),
                use_cache=False,
            )

    def test_clip_registry_and_project_rename(self) -> None:
        clear_active_clip()
        self.assertIsNone(get_active_clip())
        clip = _DummyGenerativeClip()
        register_active_clip(clip, clip_name="qwen3.5_9b_w4a8_gptq.safetensors", clip_type="minimax")
        self.assertIs(get_active_clip(), clip)

        updated = self.storage.update_project(self.pid, name="Nuevo Nombre de Proyecto", description="Nueva desc")
        self.assertEqual(updated["name"], "Nuevo Nombre de Proyecto")
        self.assertEqual(updated["description"], "Nueva desc")
        clear_active_clip()

    def test_analyze_image_with_comfy_clip_additive(self) -> None:
        from unittest.mock import patch

        class _VisionClip:
            def __init__(self):
                self.seen_images = None
                self.seen_text = None
                self.seen_sys = None

            def tokenize(self, text: str, system_prompt: str = "", thinking: bool = False, images=None):
                self.seen_text = text
                self.seen_sys = system_prompt
                self.seen_images = images
                return {"ok": True}

            def generate(self, tokens, **kwargs):
                return [1, 2, 3]

            def decode(self, ids):
                return "<think>analizando...</think>Gabardina gris con broches metálicos y ojos esmeralda."

        vclip = _VisionClip()
        with patch("llm.local_loader.resize_for_slot", side_effect=lambda img, **kw: img), patch(
            "llm.local_loader.pil_to_comfy_tensor", return_value="MOCK_TENSOR"
        ):
            chunk = analyze_image_with_comfy_clip(
                clip=vclip,
                pil_image="MOCK_PIL",
                category="CHR",
                role="face",
                existing_description="Cabello azul corto asimétrico.",
                element_name="Aria Vance",
            )

        self.assertEqual(vclip.seen_images, ["MOCK_TENSOR"])
        self.assertIn("Aria Vance", vclip.seen_text)
        self.assertIn("Cabello azul corto asimétrico.", vclip.seen_text)
        self.assertIn("Character & Costume Designer", vclip.seen_sys)
        self.assertIn("DOMAIN AUTHORITY & PURITY (CHR", vclip.seen_sys)
        self.assertIn("FORBIDDEN TO MENTION", vclip.seen_sys)
        self.assertIn("art style/medium/rendering (+STY)", vclip.seen_sys)
        self.assertIn("framing/shot size/camera angle/lens/composition (+FRM)", vclip.seen_sys)
        self.assertEqual(chunk, "Gabardina gris con broches metálicos y ojos esmeralda.")

        # Verify lighting category enforces strictly lighting extraction and ignores character/outfit/style/framing
        with patch("llm.local_loader.resize_for_slot", side_effect=lambda img, **kw: img), patch(
            "llm.local_loader.pil_to_comfy_tensor", return_value="MOCK_TENSOR"
        ):
            analyze_image_with_comfy_clip(
                clip=vclip,
                pil_image="MOCK_PIL",
                category="LIT",
                role="lighting",
                element_name="Neon Rim Light",
            )
        self.assertIn("Director of Photography (Lighting)", vclip.seen_sys)
        self.assertIn("IGNORE character identity", vclip.seen_sys)
        self.assertIn("art style/medium (+STY/+ANM)", vclip.seen_sys)
        self.assertIn("Neon Rim Light", vclip.seen_text)

        # Verify FRM and STY enforce strict domain isolation against characters/environments/each other
        with patch("llm.local_loader.resize_for_slot", side_effect=lambda img, **kw: img), patch(
            "llm.local_loader.pil_to_comfy_tensor", return_value="MOCK_TENSOR"
        ):
            analyze_image_with_comfy_clip(
                clip=vclip,
                pil_image="MOCK_PIL",
                category="FRM",
                role="composition",
                element_name="High Angle Shot",
            )
        self.assertIn("DOMAIN AUTHORITY & PURITY (FRM", vclip.seen_sys)
        self.assertIn("visual style/medium/palette (+STY/+ANM)", vclip.seen_sys)

        with patch("llm.local_loader.resize_for_slot", side_effect=lambda img, **kw: img), patch(
            "llm.local_loader.pil_to_comfy_tensor", return_value="MOCK_TENSOR"
        ):
            analyze_image_with_comfy_clip(
                clip=vclip,
                pil_image="MOCK_PIL",
                category="STY",
                role="style",
                element_name="Chinese Ink",
            )
        self.assertIn("DOMAIN AUTHORITY & PURITY (STY", vclip.seen_sys)
        self.assertIn("shot size/angle/lens/composition (+FRM)", vclip.seen_sys)

    def test_comfy_background_context_guards_missing_last_prompt_id(self) -> None:
        import sys
        import types
        from core.clip_registry import comfy_background_context

        class _MockPromptServer:
            pass

        inst = _MockPromptServer()
        srv_mod = types.ModuleType("server")
        srv_mod.PromptServer = type("PromptServer", (), {"instance": inst})

        prev_srv = sys.modules.get("server")
        sys.modules["server"] = srv_mod
        try:
            self.assertFalse(hasattr(inst, "last_prompt_id"))
            with comfy_background_context():
                self.assertTrue(hasattr(inst, "last_prompt_id"))
                self.assertIsNone(inst.last_prompt_id)
                self.assertTrue(hasattr(inst, "last_node_id"))
            # Restored cleanly on exit
            self.assertFalse(hasattr(inst, "last_prompt_id"))
        finally:
            if prev_srv is not None:
                sys.modules["server"] = prev_srv
            else:
                sys.modules.pop("server", None)

    def test_profile_registry_crud_and_import_export(self) -> None:
        reg = ProfileRegistry(self.tmp_root / "custom_profiles")
        saved = reg.save_profile(
            {
                "profile_id": "My Custom Model!",
                "display_name": "My Custom Model",
                "text_treatment": {"system_prompt": "Be concise."},
                "image_treatment": {"max_slots": 5},
            }
        )
        self.assertEqual(saved["profile_id"], "my_custom_model")
        self.assertEqual(reg.get_profile("my_custom_model")["image_treatment"]["max_slots"], 5)

        # Cannot delete last remaining profile
        with self.assertRaises(ValueError):
            reg.delete_profile("my_custom_model")

        # Import same ID with rename collision policy
        rep = reg.import_profile(saved, collision_policy="rename")
        self.assertEqual(rep["imported_ids"], ["my_custom_model_2"])
        self.assertTrue(reg.delete_profile("my_custom_model_2"))

    def test_enhance_description_preserves_nested_tokens(self) -> None:
        class _ExpandClip:
            def __init__(self) -> None:
                self.seen_template = ""

            def tokenize(self, text: str, llama_template: str = "", thinking: bool = False):
                self.seen_template = llama_template
                return {"text": text}

            def generate(self, tokens, **kwargs):
                return [1, 2]

            def decode(self, ids):
                return "<think>ok</think>En medio de la tormenta, @aria aborda @tren bajo +neon."

        exp_clip = _ExpandClip()
        expanded = enhance_description_with_comfy_clip(
            clip=exp_clip,
            text="@aria sube a @tren con +neon",
            category="KFR",
            name="Escena 1",
        )
        self.assertIn("DOMAIN AUTHORITY & PURITY (KFR", exp_clip.seen_template)
        self.assertIn("@aria", expanded)
        self.assertIn("@tren", expanded)
        self.assertIn("+neon", expanded)
        self.assertNotIn("<think>", expanded)

    def test_model_bridge_without_images_and_with_clip(self) -> None:
        # Verify NOD-03 works cleanly even when no images are attached and when CLIP is provided or None
        prj2 = self.storage.create_project("Text Only")
        self.storage.save_element(prj2["folder_id"], {"category": "CHR", "name": "Kael", "description": "Runner"})
        bundle = resolve_story_prompt(self.storage, prj2["folder_id"], "@CHR-001 running")
        enhanced = enhance_story_bundle(
            story_bundle=bundle,
            profile_id="sdxl",
            profiles_dir=PROFILES_DIR,
            cache_file=self.cache_file,
            engine="bypass_template",
        )

        out_no_clip = execute_model_bridge(enhanced, clip=None, profiles_dir=PROFILES_DIR)
        self.assertEqual(len(out_no_clip), 15)
        self.assertIsNone(out_no_clip[2])  # positive_cond
        self.assertIsNone(out_no_clip[4])  # ref_image_1

        out_with_clip = execute_model_bridge(enhanced, clip=_DummyClip(), profiles_dir=PROFILES_DIR)
        self.assertIsNotNone(out_with_clip[2])
        self.assertIn("COND(", out_with_clip[2][0][0])

    def test_model_bridge_guarantees_reference_tags_in_prompt(self) -> None:
        from unittest.mock import patch

        bundle = resolve_story_prompt(self.storage, self.pid, "@CHR-001 in @ENV-001")
        # Simulate LLM returning positive prompt that mentioned slot 1 but forgot slot 2
        enhanced_img = enhance_story_bundle(
            story_bundle=bundle,
            profile_id="minimax_h3_image",
            profiles_dir=PROFILES_DIR,
            cache_file=self.cache_file,
            engine="transformers_local",
            local_model="mock",
            use_cache=False,
            local_runner=lambda _s, _u: '{"positive": "Portrait using reference image 1 in a rainy alley.", "negative": ""}',
        )

        with patch("nodes.model_bridge.load_image_pil", return_value="MOCK_PIL"), patch(
            "nodes.model_bridge.resize_for_slot", side_effect=lambda img, **kw: img
        ), patch("nodes.model_bridge.pil_to_comfy_tensor", return_value="MOCK_TENSOR"), patch(
            "nodes.model_bridge.build_normalized_batch", return_value="MOCK_BATCH"
        ):
            out = execute_model_bridge(enhanced_img, clip=_DummyClip(), profiles_dir=PROFILES_DIR)
            # Slot 1 was already present (not duplicated), slot 2 was auto-injected into both prompt and CLIP cond
            self.assertEqual(out[0].lower().count("reference image 1"), 1)
            self.assertIn("reference image 2", out[0].lower())
            self.assertIn("reference image 2", out[2][0][0].lower())

            # Structured blocks (MiniMax H3 R2V): missing <Picture 2> inserted under [subject_definitions]
            enhanced_r2v = enhance_story_bundle(
                story_bundle=bundle,
                profile_id="minimax_h3_r2v",
                profiles_dir=PROFILES_DIR,
                cache_file=self.cache_file,
                engine="transformers_local",
                local_model="mock",
                use_cache=False,
                local_runner=lambda _s, _u: '{"positive": "[subject_definitions]\\n<Picture 1> Aria\\n\\n[detailed_description]\\n[Shot 1] Aria walks.", "negative": ""}',
            )
            out_r2v = execute_model_bridge(enhanced_r2v, clip=None, profiles_dir=PROFILES_DIR)
            self.assertIn("<Picture 1>", out_r2v[0])
            self.assertIn("<Picture 2>", out_r2v[0])
            self.assertLess(out_r2v[0].index("<Picture 2>"), out_r2v[0].index("[detailed_description]"))

            # inject_ref_tags="always" forces reference tags even on profiles with empty template (e.g. flux)
            enhanced_flux = enhance_story_bundle(
                story_bundle=bundle,
                profile_id="flux",
                profiles_dir=PROFILES_DIR,
                cache_file=self.cache_file,
                engine="bypass_template",
                use_cache=False,
            )
            out_flux_always = execute_model_bridge(
                enhanced_flux,
                clip=None,
                inject_ref_tags="always",
                profiles_dir=PROFILES_DIR,
            )
            self.assertIn("reference image 1", out_flux_always[0].lower())
            self.assertIn("reference image 2", out_flux_always[0].lower())

            # inject_ref_tags="never" leaves prompt untouched
            out_never = execute_model_bridge(
                enhanced_img,
                clip=None,
                inject_ref_tags="never",
                profiles_dir=PROFILES_DIR,
            )
            self.assertNotIn("reference image 2", out_never[0].lower())


if __name__ == "__main__":
    unittest.main()
