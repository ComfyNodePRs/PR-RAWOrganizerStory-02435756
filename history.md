# History — RawOrganizerStory (ComfyUI Story & Asset Bible Suite)

Chronological version log, architecture decisions, system code catalogs, and project evolution for **RawOrganizerStory**.

---

## Project Conventions

- **Versioning**: SemVer (`vMAJOR.MINOR.PATCH`).
- **Code Traceability**: Every system component and every narrative/visual element inside a project has a unique immutable code for unambiguous iteration.

---

## Catalog 1: Story Element Codes (Per-Project Data)

Each element saved inside a project receives a unique `<PREFIX>-<NNN>` code (e.g., `CHR-001`) and a human-readable alias (e.g., `aria`). **No element file contains generation-model-specific configuration.**

| Code | Prefix | Category | Description | Typical Contents (pure `.json` + references) |
| :--- | :---: | :--- | :--- | :--- |
| `PRJ-XXX` | — | **Project** | Root container for a story/production | Name, synopsis, counters, element index |
| `CHR-XXX` | `@` | **Character** | Actors, creatures, or main subjects | Physical traits, wardrobe, age, optional audio notes, images (face, full body, expressions) |
| `ENV-XXX` | `@` | **Environment** | Locations, interiors, exteriors, worlds | Architecture, weather, era, atmosphere, optional ambient sound, location references |
| `OBJ-XXX` | `@` | **Object / Prop** | Key interactive or iconic props | Material, scale, wear, function, visual object references |
| `KFR-XXX` | `@` | **Story / Frames** | Scene beats & start/end keyframes | Beat description, `firstframe` & `lastframe` visual slots |
| `EXP-XXX` | `+` | **Expression** | Facial expression & acting | Gaze, brow, mouth tension, emotion references |
| `LIT-XXX` | `+` | **Lighting** | Light schemes & color temperature | Key/fill/rim light, time of day, contrast, lighting references |
| `ANM-XXX` | `+` | **Animation Style** | Motion language & animated finish | 2D/3D/Stop-motion, cadence, linework, animation references |
| `MOV-XXX` | `+` | **Movement** | Camera dynamics & scene action | Camera trajectory (dolly, pan, tracking, handheld), speed, action verbs |
| `FRM-XXX` | `+` | **Framing** | Composition & cinematography | Shot size (ECU, MS, WS), angle, focal length, depth of field |
| `STY-XXX` | `+` | **Visual Style** | Global art direction & rendering | Medium (oil, cel-shading, photorealistic, 35mm), grain, color palette |

---

## Catalog 2: Architecture & System Component Codes

### Data, Persistence & Exchange (`DAT-*`)
- **`DAT-01`**: Per-project directory layout (`projects/<PRJ-ID>/project.json`, `elements/<CAT>/<CODE>.json`, `assets/<CODE>/...`).
- **`DAT-02`**: Master project JSON schema (`project.json`), 100% model-agnostic.
- **`DAT-03`**: Atomic pure element JSON schema (`<CODE>.json`): `code`, `category`, `prefix`, `alias`, `name`, `description`, `avoid`, `audio_notes` *(optional)*, `tags`, `references[]` (relative path, role, weight, caption), `created_at`, `updated_at`. **No model-bound fields.**
- **`DAT-04`**: Visual reference manager (relative project storage, WebP thumbnail generation, roles: `face`, `full_body`, `environment`, `prop`, `firstframe`, `lastframe`, `expression`, `style`, `lighting`, `composition`, `general`).
- **`DAT-05`**: **Import / Export** engine (single element `.json` or `.ros.zip` bundle with images; full project `.ros-project.zip`; collision resolution policies: `renumber` or `overwrite`).

### Syntax & Resolution Engine (`SYN-*`)
- **`SYN-01`**: Semantic-separation parser (`DEC-01`):
  - `@` queries physical entities (`CHR`, `ENV`, `OBJ`, `KFR`) — e.g., `@CHR-001`, `@aria`, `@ENV-002:0.9`.
  - `+` queries modifiers and direction (`EXP`, `LIT`, `ANM`, `MOV`, `FRM`, `STY`) — e.g., `+LIT-001`, `+FRM-003`, `+cinematic_noir`.
- **`SYN-02`**: Resolution engine compiling `ROS_STORY_BUNDLE` with pure descriptions and reference image metadata.
- **`SYN-03`**: Breadth-first recursive `@`/`+` resolution inside element descriptions with cycle protection (`seen_codes` + `max_depth = 3`).

### ComfyUI Nodes (`NOD-*`) — 3 Core Nodes
- **`NOD-01`**: `ROS_StoryHub` — Central hub selecting/managing projects, launching **Story Raw Manager (`UI-02`)**, `@`/`+` autocomplete (`UI-01`), `/` Radial Dial (`UI-05`), `story_mode` (`off`, `by_count`, or specific `KFR`), CLIP pass-through, and clean 5-pin outputs.
- **`NOD-02`**: `ROS_LLMEnhancer` — Local LLM orchestrator (`LLM-01`) governed by dual-treatment JSON profiles (`LLM-02`) with `comfy_clip_llm`, `transformers_local`, `gguf_local`, and `bypass_template` engines, domain authority & `rank_override` conflict suppression, and SHA-256 caching.
- **`NOD-03`**: `ROS_ModelBridge` — Universal output bridge receiving `ROS_ENHANCED_BUNDLE` (or `ROS_STORY_BUNDLE`) + optional `CLIP`, delivering `positive_prompt`, `negative_prompt`, `positive_cond`, `negative_cond`, `ref_image_1..9` (`1:1` synced with `<Picture 1..9>` / `reference image 1..9` via `inject_ref_tags`), `all_refs_batch`, and `slot_map_text`.

### Local LLM Orchestrator & Profiles (`LLM-*`)
- **`LLM-01`**: Strictly local model execution (`comfy_clip_llm` via ComfyUI `Load CLIP`, HuggingFace `transformers`, GGUF `llama-cpp-python` with `unload_after_run = True`, plus deterministic `bypass_template`).
- **`LLM-02`**: Dual-treatment JSON profiles (`profiles/*.json`) with `text_treatment` (`conflict_resolution`, `reference_tag_template`, `system_prompt`, `format`, `required_sections`) and `image_treatment` (`slot_order_mode`, `priority_order`, `max_slots`, `slot_resize_strategy`, `slot_multiple_of`, `empty_slot_policy`, `binding_instructions`).
- **`LLM-03`**: Deterministic SHA-256 disk prompt cache.
- **`LLM-04`**: Live Profile CRUD & Import/Export API (`UI-06`).
- **`LLM-05`**: AI description expansion (`enhance_description_with_comfy_clip`) with strict domain purity and `@`/`+` preservation.

### Universal Connectivity (`CON-*`) & Web UI (`UI-*`)
- **`CON-01`**: Deferred image processing until `NOD-03` guided by `image_treatment`.
- **`CON-02`**: Dual outputs (`STRING` + optional `CONDITIONING`) in `NOD-03`.
- **`UI-01`**: Live `@`/`+` autocomplete popup with thumbnails.
- **`UI-02`**: **Story Raw Manager** modal + global bottom-right ComfyUI toggle dock button + REST API (`/ros/api/*`).
- **`UI-03`**: Category-colored `@`/`+` syntax highlighter in `ROS_StoryHub` and `#f-desc`.
- **`UI-04A` / `UI-04B`**: Global right-click quick capture for selected text and ComfyUI images.
- **`UI-05`**: `/` Radial Dial with 2-step numeric shortcuts (`1..9, 0` → `1..9`).
- **`UI-06`**: Profile & System Prompt JSON Manager modal.
- **`UI-07`**: `✨ Expand text` + `↩ Undo` in Story Raw Manager.

---

## Version Log

### `v1.1.0` — 2026-12-11
- **Full English Localization & Documentation**: Translated all backend messages, taxonomy labels, vision/expansion prompts, all 12 profile metadata descriptions, frontend UI (`web/js/*`), demo project (`PRJ-001_demo`), tests, and created a comprehensive English `README.md`.
- **Global ComfyUI Bottom-Right Dock Button (`UI-02`)**: Added a persistent bottom-right toggle button (`#ros-global-dock-btn`) in ComfyUI to open and close Story Raw Manager from anywhere, plus automatic `sanitizeStoryHubOutputs()` cleanup for legacy `start_frame`/`end_frame` pins in older workflow JSONs.
- **Prompt-Order Slot Routing & Domain Authority (`LLM-02`)**:
  - Added `slot_order_mode` (`"prompt_order"` default / `"category_priority"` selectable) in `llm/profiles.py` and UI-06, preserving `firstframe`/`lastframe` pinning and `depth = 0` before `depth > 0`.
  - Added unified `priority_hierarchy`, `domain_authorities` (`+STY`, `+FRM`, `+LIT`, `+MOV`, `+ANM`, `+EXP`), `RANK_OVERRIDE_RULES`, and `REFACTOR_DIRECTIVE` in `llm/profiles.py` and `compile_bypass_template()`.
  - Hardened `generate_from_comfy_clip()` (`_inspect_clip_tokenize_capabilities` for `**kwargs` tokenizers) and `parse_llm_json_response()` (multiline JSON + `</think>` stripping).
  - Enforced strict domain isolation across all 10 categories in `_VISION_SPECS_BY_CATEGORY` (`llm/local_loader.py`).
  - Added `_ensure_reference_bindings_in_prompt()` and `inject_ref_tags` (`profile_default` / `always` / `never`) in `ROS_ModelBridge` (`nodes/model_bridge.py`).

### `v1.0.3` — 2026-12-10
- Strict category-focused `_VISION_SPECS_BY_CATEGORY` in `analyze_image_with_comfy_clip()`, `POST /ros/api/analyze_image_preview`, and auto-analyze/preview UI in `web/js/ros_quick_capture.js`.

### `v1.0.2` — 2026-12-10
- Tuned `system_prompt` and `image_treatment` across all existing profiles and added `ideogram_4_typography.json`, `flux_kontext.json`, `sdxl_pony.json`, and `sdxl_illustrious.json`.

### `v1.0.1` — 2026-12-10
- Added smooth hover scaling in `web/js/ros_radial_dial.js` using `--dx`/`--dy` CSS variables.

### `v1.0.0` — 2026-12-10
- Added `UI-05` (`ros_radial_dial.js`), `UI-04A`/`UI-04B` (`ros_quick_capture.js`), `UI-03`/`UI-07` in `ros_manager.js`, `UI-06` (`ros_profile_manager.js`), `SYN-03` recursive resolution, and `story_mode` (`off`/`by_count`/Story) on `ROS_StoryHub`.

### `v0.9.0` — 2026-12-09
- Added `KFR` Story/Frames category, 2-slot `firstframe`/`lastframe` visual editor, and left sidebar sublist with 3D Cover Flow.

### `v0.8.0` — 2026-12-09
- Renamed UI to **Story Raw Manager**, added project rename/duplicate/delete/open-folder, CLIP pass-through, and multimodal image analysis.

### `v0.6.0` – `v0.7.1` — 2026-12-09
- Initial 3-node ComfyUI suite, REST API (`/ros/api/*`), `@`/`+` autocomplete, Import/Export (`DAT-05`), and native `comfy_clip_llm` integration.
