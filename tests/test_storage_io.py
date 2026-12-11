"""Unit tests for DAT-01..05: Pure storage, assets, security, and Import/Export."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from core.io_exchange import (
    export_element_json,
    export_element_zip,
    export_project_zip,
    import_element_json,
    import_element_zip,
    import_project_zip,
)
from core.storage import StoryStorage
from core.taxonomy import CATEGORY_IDS

# Minimal valid 1x1 PNG bytes (no external dependency required)
TINY_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0"
    b"\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82"
)


class TestStorageAndIO(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.storage = StoryStorage(Path(self._tmp.name) / "projects")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_project_and_pure_element_schemas(self) -> None:
        prj = self.storage.create_project("Crónicas Neón", "Historia de prueba")
        self.assertEqual(prj["code"], "PRJ-001")
        self.assertNotIn("default_profile", prj)

        # Save element passing forbidden model_overrides -> must be stripped (DAT-03 purity)
        el = self.storage.save_element(
            prj["folder_id"],
            {
                "category": "CHR",
                "alias": "Aria!",
                "name": "Aria Vance",
                "description": "Detective en gabardina oscura.",
                "avoid": "estilo caricatura",
                "audio_notes": "pasos sobre asfalto mojado",
                "tags": ["protagonista", "noir", "protagonista"],
                "model_overrides": {"minimax_h3": "SHOULD BE STRIPPED"},
            },
        )
        self.assertEqual(el["code"], "CHR-001")
        self.assertEqual(el["prefix"], "@")
        self.assertEqual(el["alias"], "aria")
        self.assertEqual(el["tags"], ["protagonista", "noir"])
        self.assertNotIn("model_overrides", el)

        # Verify on-disk JSON has zero model-specific keys
        on_disk = json.loads(
            (Path(prj["project_dir"]) / "elements" / "CHR" / "CHR-001.json").read_text(encoding="utf-8")
        )
        self.assertNotIn("model_overrides", on_disk)

    def test_all_categories_autoincrement_including_kfr(self) -> None:
        prj = self.storage.create_project("All Categories")
        for cat in CATEGORY_IDS:
            el = self.storage.save_element(prj["folder_id"], {"category": cat, "name": f"Test {cat}"})
            self.assertEqual(el["code"], f"{cat}-001")
            expected_prefix = "@" if cat in ("CHR", "ENV", "OBJ", "KFR") else "+"
            self.assertEqual(el["prefix"], expected_prefix)

        el2 = self.storage.save_element(prj["folder_id"], {"category": "LIT", "name": "Rim light"})
        self.assertEqual(el2["code"], "LIT-002")

        # Verify KFR firstframe / lastframe replace_role behavior (backwards compatible with start_frame/end_frame)
        self.storage.add_reference_bytes(
            prj["folder_id"], "KFR-001", "start_v1.png", TINY_PNG, role="firstframe", replace_role=True
        )
        self.storage.add_reference_bytes(
            prj["folder_id"], "KFR-001", "end_v1.png", TINY_PNG, role="lastframe", replace_role=True
        )
        updated = self.storage.add_reference_bytes(
            prj["folder_id"], "KFR-001", "start_v2.png", TINY_PNG, role="firstframe", replace_role=True
        )
        roles = [r["role"] for r in updated["references"]]
        self.assertEqual(roles, ["firstframe", "lastframe"])
        self.assertIn("start_v2.png", updated["references"][0]["path"])

    def test_path_traversal_blocked(self) -> None:
        prj = self.storage.create_project("Security Test")
        with self.assertRaises(ValueError):
            self.storage.resolve_asset_path(prj["folder_id"], "../../etc/passwd")

    def test_reference_upload_and_delete(self) -> None:
        prj = self.storage.create_project("Refs Test")
        el = self.storage.save_element(prj["folder_id"], {"category": "CHR", "name": "Hero"})
        updated = self.storage.add_reference_bytes(
            prj["folder_id"],
            el["code"],
            "portrait.png",
            TINY_PNG,
            role="face",
            weight=0.95,
            caption="Front face",
        )
        self.assertEqual(len(updated["references"]), 1)
        ref = updated["references"][0]
        asset_fp = self.storage.resolve_asset_path(prj["folder_id"], ref["path"])
        self.assertTrue(asset_fp.is_file())

        after_del = self.storage.remove_reference(prj["folder_id"], el["code"], ref["id"])
        self.assertEqual(len(after_del["references"]), 0)
        self.assertFalse(asset_fp.exists())

    def test_export_and_import_element_json_and_zip_collisions(self) -> None:
        prj_a = self.storage.create_project("Proyecto A")
        prj_b = self.storage.create_project("Proyecto B")

        el_a = self.storage.save_element(
            prj_a["folder_id"],
            {"category": "CHR", "alias": "aria", "name": "Aria A", "description": "Original"},
        )
        self.storage.add_reference_bytes(prj_a["folder_id"], el_a["code"], "face.png", TINY_PNG, role="face")

        # Export pure JSON and re-import into same project with renumber
        exported_json = export_element_json(self.storage, prj_a["folder_id"], "CHR-001")
        rep_ren = import_element_json(self.storage, prj_a["folder_id"], exported_json, collision_policy="renumber")
        self.assertEqual(rep_ren["imported_codes"], ["CHR-002"])
        self.assertEqual(rep_ren["renumbered"], {"CHR-001": "CHR-002"})

        # Export .ros.zip and import into Proyecto B (where CHR-001 already exists)
        self.storage.save_element(prj_b["folder_id"], {"category": "CHR", "name": "Existing B"})
        zbytes = export_element_zip(self.storage, prj_a["folder_id"], "CHR-001")
        rep_zip = import_element_zip(self.storage, prj_b["folder_id"], zbytes, collision_policy="renumber")
        self.assertEqual(rep_zip["imported_codes"], ["CHR-002"])

        imported_el = self.storage.get_element(prj_b["folder_id"], "CHR-002")
        self.assertEqual(len(imported_el["references"]), 1)
        self.assertTrue(imported_el["references"][0]["path"].startswith("assets/CHR-002/"))
        self.assertTrue(
            self.storage.resolve_asset_path(prj_b["folder_id"], imported_el["references"][0]["path"]).is_file()
        )

        # Overwrite policy replaces CHR-001
        rep_ov = import_element_zip(self.storage, prj_b["folder_id"], zbytes, collision_policy="overwrite")
        self.assertEqual(rep_ov["imported_codes"], ["CHR-001"])
        self.assertEqual(self.storage.get_element(prj_b["folder_id"], "CHR-001")["name"], "Aria A")

    def test_export_and_import_full_project_zip(self) -> None:
        prj = self.storage.create_project("Full Pack", "Complete export test")
        el = self.storage.save_element(prj["folder_id"], {"category": "ENV", "alias": "alley", "name": "Alley"})
        self.storage.add_reference_bytes(prj["folder_id"], el["code"], "wide.png", TINY_PNG, role="environment")

        pack_bytes = export_project_zip(self.storage, prj["folder_id"])
        rep = import_project_zip(self.storage, pack_bytes, collision_policy="renumber")
        self.assertEqual(rep["project"]["code"], "PRJ-002")
        self.assertEqual(rep["imported_count"], 1)
        new_el = self.storage.get_element(rep["project"]["folder_id"], "ENV-001")
        self.assertTrue(
            self.storage.resolve_asset_path(rep["project"]["folder_id"], new_el["references"][0]["path"]).is_file()
        )

    def test_duplicate_and_delete_project(self) -> None:
        prj = self.storage.create_project("Proyecto Original", "Con referencias")
        el = self.storage.save_element(prj["folder_id"], {"category": "CHR", "alias": "aria", "name": "Aria"})
        self.storage.add_reference_bytes(prj["folder_id"], el["code"], "face.png", TINY_PNG, role="face")

        cloned = self.storage.duplicate_project(prj["folder_id"], new_name="Proyecto Clonado")
        self.assertEqual(cloned["code"], "PRJ-002")
        self.assertEqual(cloned["name"], "Proyecto Clonado")
        cloned_el = self.storage.get_element(cloned["folder_id"], "CHR-001")
        self.assertEqual(cloned_el["alias"], "aria")
        self.assertTrue(
            self.storage.resolve_asset_path(cloned["folder_id"], cloned_el["references"][0]["path"]).is_file()
        )

        # Delete cloned project without affecting original
        self.assertTrue(self.storage.delete_project(cloned["folder_id"]))
        self.assertEqual([p["code"] for p in self.storage.list_projects()], ["PRJ-001"])

    def test_zip_slip_ignored_safely(self) -> None:
        prj = self.storage.create_project("ZipSlip Guard")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("element.json", json.dumps({"category": "OBJ", "name": "Key"}))
            zf.writestr("../../evil.txt", "pwned")
        rep = import_element_zip(self.storage, prj["folder_id"], buf.getvalue())
        self.assertEqual(rep["imported_count"], 1)
        self.assertFalse((Path(self._tmp.name) / "evil.txt").exists())


if __name__ == "__main__":
    unittest.main()
