# RawOrganizerStory — Model-Agnostic Story Bible & Local LLM Orchestrator for ComfyUI

**RawOrganizerStory** is a ComfyUI custom-node suite and interactive Story Bible workspace designed to organize characters, environments, props, story keyframes, lighting, framing, motion, expressions, and art styles in **100% model-agnostic JSON libraries**, reference them in any prompt with `@` and `+`, and automatically compile model-native prompts + synchronized visual reference slots (`ref_image_1..9`) using your local ComfyUI `Load CLIP` (e.g., Qwen3.5) or local HuggingFace / GGUF models.

![3-Node Workflow Pipeline in ComfyUI](docs/images/workflow_3_node_pipeline.jpg)
*Full 3-node pipeline (`ROS Story Hub` → `ROS Local LLM Enhancer` → `ROS Model Bridge`) driving MiniMax H3 Image Conditioning with synchronized `ref_image_1..9` slots.*

---

## Interface Showcase

| Story Raw Manager (`UI-02`) | Live `@` / `+` Autocomplete (`UI-01`, `UI-03`) | `/` Story Raw Dial (`UI-05`) |
| :---: | :---: | :---: |
| ![Story Raw Manager UI-02](docs/images/story_raw_manager.jpg) | ![ROS Story Hub Autocomplete](docs/images/story_hub_autocomplete.jpg) | ![Story Raw Dial Radial Menu](docs/images/story_raw_dial.jpg) |
| Manage all 10 categories in a 3D Cover Flow, attach & analyze visual references (`🔍 Analyze`), and import/export `.ros-project.zip` bundles. | Color-coded `@` entities and `+` modifiers directly inside `ROS Story Hub` with thumbnail preview popups. | Press `/` in any supported prompt box to insert entities or modifiers in two keystrokes (`1–9, 0`). |

---

## Core Philosophy

1. **100% Model-Agnostic Story Data (`DAT-02`, `DAT-03`)**  
   Every project (`projects/<PRJ-ID>/project.json`) and element (`elements/<CAT>/<CODE>.json`) stores pure creative descriptions, `avoid` hints, `audio_notes`, tags, and relative reference images (`assets/<CODE>/...`) with zero model-specific syntax or prompt hacks.
2. **Dual-Treatment Model Profiles (`profiles/*.json`)**  
   All model adaptation lives inside editable JSON profiles that define both **`text_treatment`** (system prompt, output format, section structure, reference tag syntax, negative/audio support, conflict resolution) and **`image_treatment`** (slot count `1..9`, `prompt_order` vs `category_priority`, resizing strategy, pixel multiples, normalized batch settings).
3. **Domain Authority & Conflict Pruning**  
   When combining modular elements (`@CHR`, `@ENV`, `+STY`, `+FRM`, `+LIT`, etc.), dedicated `+` domain modifiers and higher-ranked prompt tokens govern their domain—automatically suppressing conflicting styles, framing, lighting, or colors from subordinate elements—while vision analysis (`🔍 Analyze`) isolates each image strictly to its own category domain.

---

## 3-Node Architecture

```text
┌─────────────────────────┐     ┌──────────────────────────┐     ┌──────────────────────────────┐
│  NOD-01: ROS_StoryHub   │ ──▶ │  NOD-02: ROS_LLMEnhancer │ ──▶ │   NOD-03: ROS_ModelBridge    │
│  • Project & Story mode │     │  • ComfyUI Load CLIP LLM │     │   • positive / negative STR  │
│  • @/+ autocomplete     │     │  • HF / GGUF / bypass    │     │   • CLIP positive / neg COND │
│  • '/' Radial Dial      │     │  • 12 Dual JSON Profiles │     │   • ref_image_1..9 (1:1 sync)│
│  • Story Raw Manager    │     │  • Domain & Rank Rules   │     │   • all_refs_batch + tag sync│
└─────────────────────────┘     └──────────────────────────┘     └──────────────────────────────┘
```

*(You can also connect `ROS_StoryHub.story_bundle` directly to `ROS_ModelBridge.bundle` to skip the LLM step and route references using the `generic` profile.)*

### Node Reference

#### `NOD-01` — `ROS_StoryHub` (*ROS Story Hub (@ / + & Raw Manager)*)
- **Required Inputs:** `project_id`, `prompt` (with `@`, `+`, and `/` Radial Dial), `max_refs` (`1..9`), `refs_per_element` (`1..3`).
- **Optional Inputs:** `clip` (optional pass-through shared with Story Raw Manager for image analysis & text expansion), `extra_audio_notes`, `story_mode` (`off`, `by_count`, or a specific `KFR` Story item), `story_count`.
- **Outputs:**
  - `story_bundle` (`ROS_BUNDLE`): Resolved entities, modifiers, nested `@`/`+` references (up to depth 3 with cycle protection), and ordered candidate images.
  - `preview_batch` (`IMAGE`): Normalized `512×512` preview batch of active references.
  - `expanded_text` (`STRING`): Human-readable model-agnostic summary.
  - `diagnostics` (`STRING`): Missing references, cross-prefix warnings, or `OK`.
  - `clip` (`CLIP`): Pass-through of the connected `CLIP`.

#### `NOD-02` — `ROS_LLMEnhancer` (*ROS Local LLM Enhancer*)
- **Required Inputs:**
  - `story_bundle` (`ROS_BUNDLE`)
  - `target_profile`: One of the JSON profiles in `profiles/` (defaults to `minimax_h3_r2v`).
  - `engine`:
    - `comfy_clip_llm` *(recommended)*: Uses ComfyUI's native generative `Load CLIP` (`clip.tokenize` → `clip.generate` → `clip.decode`, e.g., `qwen3.5_9b_w4a8_gptq.safetensors`). Automatically falls back to the `CLIP` registered on `ROS_StoryHub` if `llm_clip` is left unconnected.
    - `transformers_local` / `gguf_local`: Loads local HuggingFace folders or `.gguf` files from `ComfyUI/models/LLM/` with optional automatic VRAM unloading (`unload_after_run = True`).
    - `bypass_template`: Deterministic 0-VRAM template compiler (no LLM refactoring; formats and orders raw descriptions).
  - `system_prompt`, `temperature`, `max_new_tokens`, `seed`, `use_cache` (SHA-256 disk cache), `force_refresh`.
- **Optional Inputs:** `llm_clip` (`CLIP`), `custom_instructions`, `local_model`, `device`, `quantization`, `unload_after_run`.
- **Outputs:** `enhanced_bundle` (`ROS_BUNDLE`), `positive_prompt`, `negative_prompt`, `slot_map_text`, `debug_json`.

#### `NOD-03` — `ROS_ModelBridge` (*ROS Model Bridge (CLIP + Refs 1..9)*)
- **Required Inputs:** `bundle` (`ROS_BUNDLE` from either `ROS_LLMEnhancer` or `ROS_StoryHub`).
- **Optional Inputs:**
  - `clip` (`CLIP`): Encodes `positive_cond` and `negative_cond` when connected (leave disconnected for nodes that take raw text directly, such as MiniMax H3).
  - `override_ref_images` (`IMAGE`): Optional external image batch overriding `slot_plan`.
  - `empty_slot_override`: `profile_default` | `none` | `black_64px`.
  - `inject_ref_tags`: `profile_default` | `always` | `never` — Ensures every active `ref_image_1..N` slot has an explicit callout in `positive_prompt` before `CLIP` encoding (without duplicating tags already written by the LLM).
- **Outputs:** `positive_prompt`, `negative_prompt`, `positive_cond`, `negative_cond`, `ref_image_1`..`ref_image_9`, `all_refs_batch`, `slot_map_text`.

---

## Prompt Syntax & 10-Category Taxonomy

RawOrganizerStory enforces semantic separation between physical **Entities (`@`)** and **Direction / Style Modifiers (`+`)**:

| Prefix | Code | Category | Default Role | Domain Scope |
| :---: | :--- | :--- | :--- | :--- |
| **`@`** | `CHR-XXX` | **Characters** | `face` / `full_body` | Permanent facial features, hair, build, wardrobe, accessories |
| **`@`** | `ENV-XXX` | **Environments** | `environment` | Architecture, spatial layout, terrain, weather, surface materials |
| **`@`** | `OBJ-XXX` | **Objects / Props** | `prop` | Shape, scale, materials, patina, engravings, functional details |
| **`@`** | `KFR-XXX` | **Story / Frames** | `firstframe` / `lastframe` | Keyframe beats & video start/end frames (`story_mode`) |
| **`+`** | `EXP-XXX` | **Expressions** | `expression` | Gaze, brow, mouth tension, emotional acting |
| **`+`** | `LIT-XXX` | **Lighting** | `lighting` | Key/fill/rim light, color temperature, contrast, volumetrics |
| **`+`** | `ANM-XXX` | **Animation Style** | `style` | 2D/3D/hybrid technique, line weight, shading, cadence |
| **`+`** | `MOV-XXX` | **Movement** | `general` | Camera path (dolly, pan, tracking), speed, physical dynamics |
| **`+`** | `FRM-XXX` | **Framing** | `composition` | Shot size, angle, rule of thirds, focal length, depth of field |
| **`+`** | `STY-XXX` | **Visual Style** | `style` | Art medium, film stock, grain, color palette, global aesthetic |

### Example Prompt
```text
+noir_35mm @aria walks slowly through @callejon_lluvia:0.8 holding @reloj_laton +plano_medio_35mm +dolly_lateral +neon_contraluz +hibrido_pictorico
```
- Invoke by **alias** (`@aria`, `+noir_35mm`) or **immutable code** (`@CHR-001`, `+STY-001`).
- Optional per-token **weights** (`@callejon_lluvia:0.8`, `+neon_contraluz:1.4`) adjust prominence inside `priority_hierarchy`.
- **Nested references (`SYN-03`)**: Descriptions inside any element (e.g., a `KFR` Story beat or `OBJ`) can reference other `@`/`+` elements recursively (breadth-first, `max_depth = 3` with cycle protection). Direct prompt mentions (`depth = 0`) always take priority over nested ones (`depth > 0`).

---

## Slot Ordering, Domain Authority & Conflict Pruning

1. **Reference Slot Order (`slot_order_mode` in `image_treatment`)**
   - **`prompt_order`** *(default)*: Reference images are assigned to `ref_image_1..9` in the exact order tokens appear in the prompt (`+style @character` → `ref_image_1` = style, `ref_image_2` = character), with two safety invariants:
     1. In `story_mode`, `firstframe` and `lastframe` (`pinned_frame`) are always pinned to slots `1` and `2`.
     2. Direct prompt mentions (`depth = 0`) always precede nested mentions (`depth > 0`).
   - **`category_priority`**: Sorts slots using the profile's `priority_order` list (useful for low `max_slots` profiles such as `2` or `4` when you want `CHR`/`ENV` protected).

2. **Domain Authority & Conflict Suppression (`conflict_resolution: "rank_override"`)**
   - **`build_domain_authorities()`**: Dedicated `+` modifiers (`+STY` for visual style/palette/medium, `+FRM` for framing/composition/lens, `+LIT` for lighting, `+MOV` for camera motion, `+ANM` for animation, `+EXP` for expression) override conflicting traits embedded inside `@CHR`/`@ENV`/`@OBJ`/`@KFR` regardless of where they appear in the prompt.
   - **`priority_hierarchy`**: Unifies entities and modifiers by `(depth, -weight, appearance_order)`, giving `rank 1..2` (`primary`) the richest detail budget and compressing later ranks (`secondary`).
   - **Anti-Concatenation Refactoring**: Instructs the LLM to synthesize and rewrite from scratch into the target model's native format (`target_output_contract`), stripping `@`/`+`/`[CODE]` tokens.

---

## Interactive ComfyUI Web Features (`web/js/`)

- **Global Bottom-Right Dock Button**: Persistent **`📖 Story Raw Manager`** / **`✕ Close Story Raw`** button in the bottom-right corner of ComfyUI to open and close the Story Raw Manager panel from anywhere on the canvas.
- **Story Raw Manager (`UI-02`)**:
  - Fluid 60fps 3D Category Cover Flow across all 10 categories.
  - Project CRUD: Create, Rename, Duplicate, Delete, Open Folder (`📂 Folder`), and Import/Export (`.json`, `.ros.zip`, `.ros-project.zip` with `renumber` / `overwrite` collision policies).
  - Dedicated 2-slot **`firstframe` / `lastframe`** visual editor for `KFR` (Story) elements.
  - Primary thumbnail picker (`★ Thumbnail` / `☆ Primary`), role selector, weight slider, and Raw JSON view.
- **Live `@` / `+` Autocomplete & Category Highlighter (`UI-01`, `UI-03`)**: Color-coded tokens in `ROS_StoryHub` and the Story Raw Manager description editor, synced across zoom/scroll with thumbnail popups.
- **`/` Radial Dial (`UI-05`)**: Press `/` in `ROS_StoryHub`, Story Raw Manager, or any ComfyUI text field for 2-step numeric insertion (`/` → `1..9, 0` category → `1..9` element).
- **Right-Click Quick Capture (`UI-04A`, `UI-04B`)**:
  - Highlight text in any ComfyUI text box → Right-click → **✦ Add selection to Story Raw...**
  - Right-click any image node (`PreviewImage`, `SaveImage`, `LoadImage`) or preview `<img>` → **🖼 Add image to Story Raw...**
- **Domain-Pure AI Vision & Text Expansion (`UI-07`)**:
  - `🔍 Analyze` / `🔍 Analyze all` extracts strictly attributes belonging to the element's category (e.g., only lighting for `LIT`, only framing/optics for `FRM`, only identity/wardrobe for `CHR`).
  - `✨ Expand text` (+ `↩ Undo`) enriches drafts while pruning out-of-domain text and preserving nested `@`/`+` tokens.
- **Profiles & System Prompts Manager (`UI-06`)**: Open **`⚙ Manage JSON Profiles (UI-06)`** on `ROS_LLMEnhancer` to edit, duplicate, import/export, or switch `slot_order_mode` and `conflict_resolution` live without restarting ComfyUI.

---

## Included Model Profiles (`profiles/`)

| Profile ID | Target Model | Reference Tag | Max Slots |
| :--- | :--- | :--- | :---: |
| `minimax_h3_r2v` | MiniMax H3 Reference-to-Video (Ref2VA) | `<Picture {index}>` | 9 |
| `minimax_h3_t2v_i2v` | MiniMax H3 T2V / I2V / First-Last Frame | `<Picture {index}>` | 2 |
| `minimax_h3_image` | MiniMax H3 Image (Multi-Reference / Edit) | `reference image {index}` | 9 |
| `ideogram_4` | Ideogram 4 — Scenes & Character Consistency | *(visual input)* | 4 |
| `ideogram_4_typography` | Ideogram 4 — Posters, Design & Typography | *(visual input)* | 4 |
| `flux` | Flux (Dev / Schnell / Redux) | *(visual input)* | 4 |
| `flux_kontext` | Flux Kontext (Reference Editing) | *(visual input)* | 4 |
| `sdxl` | SDXL Base / Realism (CLIP-L + CLIP-G) | *(visual input)* | 4 |
| `sdxl_pony` | Pony Diffusion V6 / V7 | *(visual input)* | 4 |
| `sdxl_illustrious` | Illustrious XL / ILXL | *(visual input)* | 4 |
| `wan_video` | Wan 2.1 / 2.2 (T2V / I2V / VACE / Phantom) | *(visual input)* | 4 |
| `generic` | Universal / Generic | *(visual input)* | 9 |

---

## Installation

1. Clone or place this repository inside `ComfyUI/custom_nodes/RawOrganizerStory`:
   ```bash
   git clone https://github.com/zze1l/RAWOrganizerStory.git
   ```
2. Install the minimal dependency (`Pillow` is usually already installed in ComfyUI):
   ```bash
   pip install -r requirements.txt
   ```
   *(Optional, only needed for `engine = "gguf_local"`)*:
   ```bash
   pip install llama-cpp-python>=0.2.80
   ```
3. *(Recommended)* Load a generative multimodal `CLIP` model (e.g., `qwen3.5_9b_w4a8_gptq.safetensors`) via ComfyUI's **Load CLIP** node and connect it to `ROS_StoryHub.clip` and/or `ROS_LLMEnhancer.llm_clip` with `engine = "comfy_clip_llm"`.  
   Alternatively, place local HuggingFace folders (with `config.json`) or `.gguf` models inside `ComfyUI/models/LLM/`.
4. Restart ComfyUI. Nodes appear under the **`RawOrganizerStory`** category.

---

## Quick Start Workflows

### 1. MiniMax H3 (`MiniMaxH3ReferenceToVideo` / `MiniMaxH3Image`)
1. Add **`ROS_StoryHub`** (`NOD-01`) or click the bottom-right **`📖 Story Raw Manager`** button to create/edit your characters, environments, styles, or `KFR` Story frames.
2. Write your prompt with `@` and `+` (or use `/` for the Radial Dial), or enable `story_mode` (`by_count` or a specific `KFR` scene) to drive video generation from `firstframe` & `lastframe`.
3. Connect `story_bundle` → **`ROS_LLMEnhancer`** (`NOD-02`), select `minimax_h3_r2v` or `minimax_h3_image`, set `engine = comfy_clip_llm`, and connect your generative `Load CLIP`.
4. Connect `enhanced_bundle` → **`ROS_ModelBridge`** (`NOD-03`) (leave `ROS_ModelBridge.clip` unconnected if your target node takes raw text directly).
5. Wire `positive_prompt` and `ref_image_1..9` into your MiniMax H3 node—tags (`<Picture 1..9>` or `reference image 1..9`) stay synchronized **1:1** with `ref_image_1..9`.

### 2. Universal Image / Video Workflows (Flux, SDXL, Ideogram 4, Wan 2.1/2.2)
1. Set `target_profile` in `ROS_LLMEnhancer` to `flux`, `flux_kontext`, `ideogram_4`, `sdxl`, `sdxl_pony`, `sdxl_illustrious`, `wan_video`, or a custom profile created in `UI-06`.
2. Connect your generation model's `CLIP` to `ROS_ModelBridge.clip`.
3. Use `positive_cond` / `negative_cond` with your sampler and `all_refs_batch` (or `ref_image_1..4`) with IP-Adapter, Flux Redux, ControlNet, or Wan VACE.

---

## Running Tests

Run the unit and integration test suite from the repository root using your Python / ComfyUI Python executable:

```bash
python -m unittest discover -s tests -v
```

For full version history and architecture code catalogs (`DAT-*`, `SYN-*`, `NOD-*`, `LLM-*`, `CON-*`, `UI-*`), see [history.md](history.md).
