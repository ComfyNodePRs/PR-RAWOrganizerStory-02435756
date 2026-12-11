/**
 * UI-02: Story Raw Manager modal inside ComfyUI.
 * Features:
 *   - Project management: Create (+), Rename (✎), Duplicate (⧉), Delete (🗑), Open Storage Folder (📂), Import/Export
 *   - Fluid 3D Cover Flow for the 9 main categories (@ CHR·ENV·OBJ·KFR / + LIT·ANM·MOV·FRM·STY)
 *     with representative SVG icons and silky 60fps mouse-glide animation
 *   - Left sidebar sublist of elements in the active category + right-hand visual/JSON editor
 *   - Dedicated Start Frame / End Frame 2-slot visual editor for KFR (Frames) selectable directly on NOD-01
 *   - Call/Copy elements by @alias / +alias while keeping immutable codes (CHR-001, KFR-001)
 *   - Multimodal "🔍 Analizar" / "🔍 Analizar todas" using the CLIP connected to ROS Story Hub
 */

import {
  analyzeReference,
  createProject,
  deleteElement,
  deleteProject,
  deleteReference,
  duplicateProject,
  enhanceDescription,
  getAssetUrl,
  getExportElementUrl,
  getExportProjectUrl,
  importElementFile,
  importElementJsonPayload,
  importProjectZipFile,
  listElements,
  listProjects,
  openStorageFolder,
  saveElement,
  updateProject,
  uploadReference,
} from "./ros_api.js";
import { attachAutocomplete } from "./ros_autocomplete.js";
import { attachPromptHighlighter } from "./ros_highlighter.js";
import { attachSlashDial } from "./ros_radial_dial.js";

const CATEGORIES = [
  { id: "CHR", label: "Characters", prefix: "@", accent: "#818cf8" },
  { id: "ENV", label: "Environments", prefix: "@", accent: "#34d399" },
  { id: "OBJ", label: "Objects", prefix: "@", accent: "#fbbf24" },
  { id: "KFR", label: "Story / Frames", prefix: "@", accent: "#22d3ee" },
  { id: "EXP", label: "Expressions", prefix: "+", accent: "#fb923c" },
  { id: "LIT", label: "Lighting", prefix: "+", accent: "#fde047" },
  { id: "ANM", label: "Animation", prefix: "+", accent: "#f472b6" },
  { id: "MOV", label: "Movement", prefix: "+", accent: "#38bdf8" },
  { id: "FRM", label: "Framing", prefix: "+", accent: "#c084fc" },
  { id: "STY", label: "Visual Style", prefix: "+", accent: "#fb7185" },
];

const ROLES = [
  "face",
  "full_body",
  "environment",
  "prop",
  "firstframe",
  "lastframe",
  "expression",
  "style",
  "lighting",
  "composition",
  "general",
];
const STYLE_ID = "ros-manager-styles";

function getCategoryIconSvg(catId, accent = "#818cf8") {
  const icons = {
    CHR: `<circle cx="48" cy="28" r="13" fill="${accent}" opacity="0.9"/><path d="M22 68 C22 49 74 49 74 68" fill="${accent}" opacity="0.55"/><circle cx="48" cy="28" r="17" fill="none" stroke="${accent}" stroke-width="1.5" opacity="0.35"/>`,
    ENV: `<rect x="14" y="34" width="14" height="34" rx="2" fill="${accent}" opacity="0.45"/><rect x="31" y="20" width="18" height="48" rx="2" fill="${accent}" opacity="0.85"/><path d="M52 68 L68 38 L84 68 Z" fill="${accent}" opacity="0.6"/><circle cx="72" cy="22" r="6" fill="${accent}" opacity="0.75"/>`,
    OBJ: `<polygon points="48,14 74,28 74,54 48,68 22,54 22,28" fill="${accent}" opacity="0.28" stroke="${accent}" stroke-width="2.5"/><polyline points="22,28 48,42 74,28" fill="none" stroke="${accent}" stroke-width="2"/><line x1="48" y1="42" x2="48" y2="68" stroke="${accent}" stroke-width="2"/>`,
    // KFR: Start Frame -> End Frame cinema filmstrip keyframes
    KFR: `<rect x="10" y="20" width="30" height="36" rx="4" fill="${accent}" opacity="0.22" stroke="${accent}" stroke-width="2.2"/><polygon points="21,31 32,38 21,45" fill="${accent}"/><rect x="56" y="20" width="30" height="36" rx="4" fill="${accent}" opacity="0.22" stroke="${accent}" stroke-width="2.2"/><rect x="66" y="32" width="10" height="12" rx="1.5" fill="${accent}"/><path d="M42 38 L53 38" stroke="${accent}" stroke-width="2.2" stroke-linecap="round"/><polygon points="55,38 49,34 49,42" fill="${accent}"/>`,
    // EXP: Expressive emotion / theater face mask
    EXP: `<circle cx="48" cy="38" r="24" fill="${accent}" opacity="0.18" stroke="${accent}" stroke-width="2.5"/><path d="M35 31 Q39 27 43 31" fill="none" stroke="${accent}" stroke-width="2.4" stroke-linecap="round"/><path d="M53 31 Q57 27 61 31" fill="none" stroke="${accent}" stroke-width="2.4" stroke-linecap="round"/><path d="M35 45 Q48 56 61 45" fill="none" stroke="${accent}" stroke-width="2.6" stroke-linecap="round"/><path d="M33 24 L43 26" stroke="${accent}" stroke-width="1.8" stroke-linecap="round" opacity="0.7"/><path d="M63 24 L53 26" stroke="${accent}" stroke-width="1.8" stroke-linecap="round" opacity="0.7"/>`,
    LIT: `<circle cx="64" cy="24" r="10" fill="${accent}" opacity="0.95"/><polygon points="64,24 14,68 58,68" fill="${accent}" opacity="0.32"/><line x1="64" y1="8" x2="64" y2="12" stroke="${accent}" stroke-width="2" stroke-linecap="round"/><line x1="78" y1="24" x2="82" y2="24" stroke="${accent}" stroke-width="2" stroke-linecap="round"/><line x1="74" y1="14" x2="77" y2="11" stroke="${accent}" stroke-width="2" stroke-linecap="round"/>`,
    ANM: `<circle cx="28" cy="48" r="10" fill="${accent}" opacity="0.25"/><circle cx="46" cy="40" r="12" fill="${accent}" opacity="0.52"/><circle cx="66" cy="32" r="14" fill="${accent}" opacity="0.92"/><path d="M22 58 Q48 56 76 42" fill="none" stroke="${accent}" stroke-width="2" stroke-dasharray="4 3" opacity="0.65"/>`,
    MOV: `<path d="M16 54 Q46 18 76 36" fill="none" stroke="${accent}" stroke-width="3.5" stroke-linecap="round"/><polygon points="82,40 68,28 70,44" fill="${accent}"/><rect x="12" y="48" width="16" height="12" rx="2.5" fill="${accent}" opacity="0.75"/>`,
    FRM: `<rect x="16" y="18" width="64" height="44" rx="4" fill="${accent}" opacity="0.14" stroke="${accent}" stroke-width="2.5"/><line x1="37" y1="18" x2="37" y2="62" stroke="${accent}" stroke-width="1.2" opacity="0.55"/><line x1="59" y1="18" x2="59" y2="62" stroke="${accent}" stroke-width="1.2" opacity="0.55"/><line x1="16" y1="33" x2="80" y2="33" stroke="${accent}" stroke-width="1.2" opacity="0.55"/><line x1="16" y1="47" x2="80" y2="47" stroke="${accent}" stroke-width="1.2" opacity="0.55"/><circle cx="59" cy="33" r="3.5" fill="${accent}"/>`,
    STY: `<rect x="18" y="20" width="18" height="42" rx="4" fill="#818cf8" opacity="0.88"/><rect x="39" y="20" width="18" height="42" rx="4" fill="#34d399" opacity="0.88"/><rect x="60" y="20" width="18" height="42" rx="4" fill="${accent}" opacity="0.92"/>`,
  };
  return `<svg viewBox="0 0 96 76" class="ros-cf-svg" xmlns="http://www.w3.org/2000/svg">${icons[catId] || icons.OBJ}</svg>`;
}

function ensureStyles() {
  const existing = document.getElementById(STYLE_ID);
  if (existing) existing.remove();
  const style = document.createElement("style");
  style.id = STYLE_ID;
  style.textContent = `
    .ros-overlay {
      position: fixed; inset: 0; z-index: 10040;
      background: rgba(0, 0, 0, 0.68);
      display: flex; align-items: center; justify-content: center;
      padding: 16px;
      font-family: system-ui, -apple-system, sans-serif;
      color: var(--input-text, #eceef5);
    }
    .ros-modal {
      width: min(1180px, 96vw);
      height: min(880px, 94vh);
      background: var(--comfy-menu-bg, #191b22);
      border: 1px solid var(--border-color, #3b3f52);
      border-radius: 14px;
      display: flex; flex-direction: column;
      overflow: hidden;
      box-shadow: 0 24px 64px rgba(0, 0, 0, 0.65);
    }
    .ros-header {
      padding: 10px 16px;
      border-bottom: 1px solid var(--border-color, #2f3344);
      display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px;
      background: rgba(255, 255, 255, 0.02);
    }
    .ros-row { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
    .ros-badge {
      font-family: monospace; font-size: 11px; font-weight: 700;
      padding: 2px 7px; border-radius: 6px;
      background: rgba(99, 102, 241, 0.22); color: #a5b4fc;
      border: 1px solid rgba(99, 102, 241, 0.4);
    }
    .ros-badge-muted {
      font-family: monospace; font-size: 11px;
      padding: 2px 7px; border-radius: 6px;
      background: rgba(255, 255, 255, 0.06); color: var(--descrip-text, #9ca3af);
      border: 1px solid var(--border-color, #3b3f52);
    }
    .ros-btn {
      font-size: 12px; padding: 5px 10px; border-radius: 7px;
      border: 1px solid var(--border-color, #3b3f52);
      background: var(--comfy-input-bg, #232633);
      color: var(--input-text, #eceef5);
      cursor: pointer; font-weight: 500;
      white-space: nowrap;
    }
    .ros-btn:hover:not(:disabled) { border-color: #818cf8; }
    .ros-btn:disabled { opacity: 0.45; cursor: not-allowed; }
    .ros-btn-primary {
      background: #4f46e5; border-color: #6366f1; color: #ffffff; font-weight: 600;
    }
    .ros-btn-primary:hover:not(:disabled) { background: #4338ca; }
    .ros-btn-accent {
      background: rgba(16, 185, 129, 0.16); border-color: #10b981; color: #6ee7b7; font-weight: 600;
    }
    .ros-btn-accent:hover:not(:disabled) { background: rgba(16, 185, 129, 0.28); }
    .ros-btn-danger {
      border-color: #ef4444; color: #f87171; background: rgba(239, 68, 68, 0.08);
    }
    .ros-btn-danger:hover:not(:disabled) { background: rgba(239, 68, 68, 0.2); }
    .ros-select, .ros-input, .ros-textarea {
      font-size: 12px; padding: 6px 9px; border-radius: 7px;
      border: 1px solid var(--border-color, #3b3f52);
      background: var(--comfy-input-bg, #12141a);
      color: var(--input-text, #eceef5);
      box-sizing: border-box;
    }
    .ros-input, .ros-textarea { width: 100%; }
    .ros-textarea { resize: vertical; font-family: inherit; line-height: 1.48; }

    /* Fluid 3D Cover Flow for the 9 Main Categories */
    .ros-cf-shell {
      position: relative;
      border-bottom: 1px solid var(--border-color, #2f3344);
      background: radial-gradient(ellipse at center, rgba(99, 102, 241, 0.13) 0%, rgba(0, 0, 0, 0.26) 75%);
      padding: 8px 44px 10px;
      user-select: none;
      flex-shrink: 0;
    }
    .ros-cf-stage {
      position: relative;
      height: 130px;
      perspective: 960px;
      overflow: hidden;
      display: flex;
      align-items: center;
      justify-content: center;
      cursor: ew-resize;
    }
    .ros-cf-card {
      position: absolute;
      width: 152px;
      height: 120px;
      border-radius: 12px;
      background: var(--comfy-input-bg, #151822);
      border: 1px solid var(--border-color, #3b3f52);
      overflow: hidden;
      cursor: pointer;
      display: flex;
      flex-direction: column;
      will-change: transform, opacity;
      box-shadow: 0 10px 24px rgba(0, 0, 0, 0.45);
      transition: border-color 0.18s ease, box-shadow 0.2s ease;
    }
    .ros-cf-card.is-selected {
      border-color: #818cf8;
      box-shadow: 0 12px 30px rgba(79, 70, 229, 0.42), 0 0 0 1.5px rgba(129, 140, 248, 0.55);
    }
    .ros-cf-card:hover { border-color: #a5b4fc; }
    .ros-cf-media {
      position: relative;
      height: 72px;
      background: #0f1118;
      display: flex;
      align-items: center;
      justify-content: center;
    }
    .ros-cf-svg { width: 72px; height: 56px; display: block; }
    .ros-cf-count-pill {
      position: absolute; top: 5px; right: 6px;
      font-family: monospace; font-size: 10px; font-weight: 700;
      padding: 1px 6px; border-radius: 999px;
      background: rgba(15, 17, 24, 0.85);
      border: 1px solid rgba(255, 255, 255, 0.14);
      color: #e5e7eb;
    }
    .ros-cf-prefix-pill {
      position: absolute; top: 5px; left: 6px;
      font-family: monospace; font-size: 10px; font-weight: 700;
      padding: 1px 6px; border-radius: 6px;
      background: rgba(99, 102, 241, 0.22);
      color: #c7d2fe;
    }
    .ros-cf-caption {
      flex: 1; padding: 4px 8px;
      display: flex; flex-direction: column; justify-content: center; align-items: center; text-align: center;
      background: rgba(255, 255, 255, 0.025);
    }
    .ros-cf-title {
      font-size: 12px; font-weight: 700; color: var(--input-text, #f3f4f6);
      white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 100%;
    }
    .ros-cf-sub { font-family: monospace; font-size: 10px; color: var(--descrip-text, #9ca3af); }
    .ros-cf-nav {
      position: absolute; top: 50%; transform: translateY(-50%); z-index: 30;
      width: 30px; height: 48px; border-radius: 8px;
      border: 1px solid var(--border-color, #3b3f52);
      background: rgba(20, 22, 30, 0.88); color: #e5e7eb;
      cursor: pointer; font-size: 14px;
      display: flex; align-items: center; justify-content: center;
    }
    .ros-cf-nav:hover:not(:disabled) { border-color: #818cf8; background: rgba(79, 70, 229, 0.45); }
    .ros-cf-nav:disabled { opacity: 0.25; cursor: default; }
    .ros-cf-prev { left: 8px; }
    .ros-cf-next { right: 8px; }

    /* Master-Detail Body with Restored Left Sidebar Sublist */
    .ros-body {
      flex: 1; min-height: 0;
      display: grid;
      grid-template-columns: 295px 1fr;
    }
    @media (max-width: 780px) {
      .ros-body { grid-template-columns: 1fr; }
    }
    .ros-sidebar-wrap {
      border-right: 1px solid var(--border-color, #2f3344);
      background: rgba(0, 0, 0, 0.16);
      display: flex; flex-direction: column;
      min-height: 0;
    }
    .ros-sidebar-head {
      padding: 8px 10px;
      border-bottom: 1px solid var(--border-color, #2f3344);
      display: flex; align-items: center; gap: 6px;
      background: rgba(255, 255, 255, 0.02);
    }
    .ros-sidebar {
      flex: 1; min-height: 0; overflow-y: auto;
    }
    .ros-el-card {
      padding: 9px 11px;
      border-bottom: 1px solid rgba(255, 255, 255, 0.05);
      display: flex; gap: 10px; align-items: flex-start; cursor: pointer;
    }
    .ros-el-card:hover { background: rgba(255, 255, 255, 0.04); }
    .ros-el-card.active {
      background: rgba(99, 102, 241, 0.2);
      border-left: 3px solid #818cf8;
      padding-left: 8px;
    }
    .ros-thumb-sm {
      width: 58px; height: 44px; border-radius: 6px; object-fit: cover;
      border: 1px solid var(--border-color, #3b3f52);
      background: #12141a; flex-shrink: 0;
      display: flex; align-items: center; justify-content: center;
      font-family: monospace; font-size: 10px; color: #9ca3af;
    }

    .ros-detail {
      min-height: 0;
      overflow-y: auto; padding: 14px 16px;
      display: flex; flex-direction: column; gap: 12px;
    }
    .ros-grid-2 { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
    .ros-grid-3 { display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 10px; }
    @media (max-width: 680px) {
      .ros-grid-2, .ros-grid-3 { grid-template-columns: 1fr; }
    }
    .ros-label { display: block; font-size: 11px; color: var(--descrip-text, #9ca3af); margin-bottom: 4px; }
    .ros-ref-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(290px, 1fr)); gap: 12px; }
    .ros-ref-card {
      background: var(--comfy-input-bg, #12141a);
      border: 1px solid var(--border-color, #3b3f52);
      border-radius: 9px; padding: 10px;
      display: flex; gap: 10px; align-items: flex-start;
    }
    .ros-ref-img {
      width: 96px; height: 76px; object-fit: cover; border-radius: 6px;
      border: 1px solid var(--border-color, #3b3f52); flex-shrink: 0;
    }

    /* Dedicated Start / End Keyframe Slots for KFR */
    .ros-kfr-grid {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 12px;
    }
    @media (max-width: 680px) {
      .ros-kfr-grid { grid-template-columns: 1fr; }
    }
    .ros-kfr-slot {
      background: var(--comfy-input-bg, #12141a);
      border: 1px solid var(--border-color, #3b3f52);
      border-radius: 10px;
      padding: 10px;
      display: flex; flex-direction: column; gap: 8px;
    }
    .ros-kfr-preview {
      width: 100%; height: 170px;
      border-radius: 7px;
      border: 1px dashed var(--border-color, #3b3f52);
      background: #0d0f15;
      display: flex; align-items: center; justify-content: center;
      overflow: hidden;
      font-size: 12px; color: var(--descrip-text, #9ca3af);
    }
    .ros-kfr-preview img {
      width: 100%; height: 100%; object-fit: contain; display: block;
    }

    .ros-json-pre {
      background: #0f1117; border: 1px solid var(--border-color, #3b3f52);
      border-radius: 8px; padding: 12px; font-family: monospace; font-size: 12px;
      overflow: auto; white-space: pre; color: #c7d2fe; margin: 0;
    }
    .ros-status {
      font-size: 12px; padding: 7px 16px;
      border-top: 1px solid var(--border-color, #2f3344);
      display: flex; justify-content: space-between; align-items: center; gap: 10px;
      color: var(--descrip-text, #9ca3af);
    }
  `;
  document.head.appendChild(style);
}

function notifyManagerState(isOpen) {
  window.dispatchEvent(new CustomEvent("ros-manager-state-changed", { detail: { open: Boolean(isOpen) } }));
}

export function isStoryRawManagerOpen() {
  return Boolean(document.getElementById("ros-manager-overlay"));
}

export function closeStoryRawManager() {
  const overlay = document.getElementById("ros-manager-overlay");
  if (!overlay) return false;
  if (typeof overlay._rosClose === "function") {
    overlay._rosClose();
  } else {
    overlay.remove();
    notifyManagerState(false);
  }
  return true;
}

export async function toggleStoryRawManager(options = {}) {
  if (isStoryRawManagerOpen()) {
    closeStoryRawManager();
    return false;
  }
  await openStoryRawManager(options);
  return true;
}

export async function openStoryRawManager({
  initialProjectId = null,
  onProjectsChanged = null,
  onElementsChanged = null,
  getClipHint = null,
} = {}) {
  ensureStyles();

  const prev = document.getElementById("ros-manager-overlay");
  if (prev) {
    if (typeof prev._rosClose === "function") {
      prev._rosClose();
    } else {
      prev.remove();
    }
  }

  const overlay = document.createElement("div");
  overlay.id = "ros-manager-overlay";
  overlay.className = "ros-overlay";

  const state = {
    projects: [],
    projectId: initialProjectId,
    category: "CHR",
    elements: [],
    selectedCode: null,
    search: "",
    viewMode: "visual",
  };

  const cfState = {
    currentPos: 0,
    targetPos: 0,
    rafId: null,
    cards: [],
  };

  overlay.innerHTML = `
    <div class="ros-modal">
      <div class="ros-header">
        <div class="ros-row">
          <strong style="font-size:15px;">Story Raw Manager</strong>
          <span class="ros-badge">UI-02</span>
        </div>
        <div class="ros-row">
          <select id="ros-prj-select" class="ros-select" style="max-width:220px;"></select>
          <button id="ros-btn-rename-prj" class="ros-btn" title="Rename current project">✎ Rename</button>
          <button id="ros-btn-dup-prj" class="ros-btn" title="Duplicate entire project (JSON + images)">⧉ Duplicate</button>
          <button id="ros-btn-del-prj" class="ros-btn ros-btn-danger" title="Delete current project">🗑 Delete</button>
          <button id="ros-btn-new-prj" class="ros-btn">+ Project</button>
          <button id="ros-btn-open-folder" class="ros-btn" title="Open storage folder in file explorer">📂 Folder</button>
          <button id="ros-btn-import" class="ros-btn">↓ Import</button>
          <button id="ros-btn-export-prj" class="ros-btn">↑ .zip</button>
          <button id="ros-btn-close" class="ros-btn">✕</button>
        </div>
      </div>

      <!-- Fluid 3D Cover Flow for the 10 Main Categories -->
      <div class="ros-cf-shell">
        <button id="ros-cf-prev" class="ros-cf-nav ros-cf-prev" title="Previous category">◀</button>
        <div id="ros-cf-stage" class="ros-cf-stage"></div>
        <button id="ros-cf-next" class="ros-cf-nav ros-cf-next" title="Next category">▶</button>
      </div>

      <!-- Restored Left Sidebar Sublist + Right Visual/JSON Editor -->
      <div class="ros-body">
        <div class="ros-sidebar-wrap">
          <div class="ros-sidebar-head">
            <input id="ros-search" class="ros-input" placeholder="Search alias, code..." />
            <button id="ros-btn-new-el" class="ros-btn ros-btn-primary">+ New</button>
          </div>
          <div id="ros-sidebar" class="ros-sidebar"></div>
        </div>
        <div id="ros-detail" class="ros-detail"></div>
      </div>

      <div class="ros-status">
        <span id="ros-status-msg">Ready — glide across categories and click to open</span>
        <span style="font-family:monospace;">@alias = CHR·ENV·OBJ·KFR &nbsp;|&nbsp; +alias = EXP·LIT·ANM·MOV·FRM·STY</span>
      </div>
    </div>
  `;

  document.body.appendChild(overlay);
  notifyManagerState(true);

  const $ = (sel) => overlay.querySelector(sel);
  const setStatus = (msg) => {
    $("#ros-status-msg").textContent = msg;
  };

  function closeModal() {
    if (cfState.rafId !== null) {
      cancelAnimationFrame(cfState.rafId);
      cfState.rafId = null;
    }
    overlay.remove();
    notifyManagerState(false);
  }
  overlay._rosClose = closeModal;

  // =========================================================================
  // FLUID 60FPS 3D COVER FLOW FOR THE 9 MAIN CATEGORIES
  // =========================================================================
  function buildCategoryCoverFlowCards() {
    const stage = $("#ros-cf-stage");
    stage.innerHTML = "";
    cfState.cards = CATEGORIES.map((cat, idx) => {
      const card = document.createElement("div");
      card.className = "ros-cf-card";
      card.dataset.cat = cat.id;
      card.dataset.idx = String(idx);
      card.innerHTML = `
        <div class="ros-cf-media">
          <span class="ros-cf-prefix-pill">${cat.prefix}${cat.id}</span>
          <span class="ros-cf-count-pill" data-count-for="${cat.id}">0</span>
          ${getCategoryIconSvg(cat.id, cat.accent)}
        </div>
        <div class="ros-cf-caption">
          <div class="ros-cf-title">${cat.label}</div>
          <div class="ros-cf-sub">${cat.id === "KFR" ? "Start / End Video" : cat.prefix === "@" ? "Entity" : "Direction / Style"}</div>
        </div>
      `;
      card.addEventListener("click", (e) => {
        e.stopPropagation();
        selectCategoryByIndex(idx);
      });
      stage.appendChild(card);
      return card;
    });
  }

  function updateCategoryCountsAndSelection() {
    const activeIdx = Math.max(0, CATEGORIES.findIndex((c) => c.id === state.category));
    cfState.cards.forEach((card, idx) => {
      const cat = CATEGORIES[idx];
      const count = state.elements.filter((e) => e.category === cat.id).length;
      const badge = card.querySelector(`[data-count-for="${cat.id}"]`);
      if (badge) badge.textContent = String(count);
      card.classList.toggle("is-selected", idx === activeIdx);
    });
    $("#ros-cf-prev").disabled = activeIdx <= 0;
    $("#ros-cf-next").disabled = activeIdx >= CATEGORIES.length - 1;
  }

  function layoutCoverFlowAt(pos) {
    const stageWidth = $("#ros-cf-stage")?.clientWidth || 960;
    const baseStep = Math.min(126, Math.max(88, stageWidth / 8.0));

    cfState.cards.forEach((card, idx) => {
      const offset = idx - pos;
      const absOff = Math.abs(offset);
      const sign = offset < 0 ? -1 : 1;

      const tx = offset * baseStep - sign * Math.min(absOff, 1) * 6;
      const tz = -Math.min(190, absOff * 54);
      const rotY = -Math.max(-42, Math.min(42, offset * 22));
      const scale = Math.max(0.66, 1.0 - absOff * 0.105);
      const opacity = Math.max(0.26, 1.0 - absOff * 0.175);
      const zIndex = Math.round(50 - absOff * 10);

      card.style.transform = `translate3d(${tx.toFixed(2)}px, 0, ${tz.toFixed(2)}px) rotateY(${rotY.toFixed(2)}deg) scale(${scale.toFixed(3)})`;
      card.style.opacity = opacity.toFixed(3);
      card.style.zIndex = String(zIndex);
    });
  }

  function startCoverFlowLoop() {
    if (cfState.rafId !== null) return;
    const tick = () => {
      if (!document.body.contains(overlay)) {
        cfState.rafId = null;
        return;
      }
      const diff = cfState.targetPos - cfState.currentPos;
      if (Math.abs(diff) > 0.002) {
        cfState.currentPos += diff * 0.16;
        layoutCoverFlowAt(cfState.currentPos);
        cfState.rafId = requestAnimationFrame(tick);
      } else {
        cfState.currentPos = cfState.targetPos;
        layoutCoverFlowAt(cfState.currentPos);
        cfState.rafId = null;
      }
    };
    cfState.rafId = requestAnimationFrame(tick);
  }

  function setCoverFlowTarget(pos) {
    cfState.targetPos = Math.max(0, Math.min(CATEGORIES.length - 1, pos));
    startCoverFlowLoop();
  }

  function selectCategoryByIndex(idx) {
    const clamped = Math.max(0, Math.min(CATEGORIES.length - 1, idx));
    const cat = CATEGORIES[clamped];
    state.category = cat.id;
    const list = getFiltered();
    state.selectedCode = list[0]?.code || null;
    setCoverFlowTarget(clamped);
    updateCategoryCountsAndSelection();
    renderSidebar();
    renderDetail();
  }

  const cfStage = $("#ros-cf-stage");
  cfStage.addEventListener("mousemove", (e) => {
    const rect = cfStage.getBoundingClientRect();
    if (rect.width <= 0) return;
    const pad = rect.width * 0.09;
    const t = Math.max(0, Math.min(1, (e.clientX - rect.left - pad) / Math.max(1, rect.width - pad * 2)));
    setCoverFlowTarget(t * (CATEGORIES.length - 1));
  });

  cfStage.addEventListener("mouseleave", () => {
    const activeIdx = Math.max(0, CATEGORIES.findIndex((c) => c.id === state.category));
    setCoverFlowTarget(activeIdx);
  });

  cfStage.addEventListener(
    "wheel",
    (e) => {
      const delta = Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.deltaY;
      if (Math.abs(delta) < 4) return;
      e.preventDefault();
      const activeIdx = Math.max(0, CATEGORIES.findIndex((c) => c.id === state.category));
      selectCategoryByIndex(activeIdx + (delta > 0 ? 1 : -1));
    },
    { passive: false }
  );

  $("#ros-cf-prev").addEventListener("click", () => {
    const activeIdx = Math.max(0, CATEGORIES.findIndex((c) => c.id === state.category));
    selectCategoryByIndex(activeIdx - 1);
  });
  $("#ros-cf-next").addEventListener("click", () => {
    const activeIdx = Math.max(0, CATEGORIES.findIndex((c) => c.id === state.category));
    selectCategoryByIndex(activeIdx + 1);
  });

  // =========================================================================
  // DATA REFRESH, LEFT SIDEBAR SUBLIST & DETAIL EDITOR
  // =========================================================================
  async function refreshProjects(selectId = null, syncHostSelection = false) {
    state.projects = await listProjects();
    if (selectId && state.projects.some((p) => p.folder_id === selectId)) {
      state.projectId = selectId;
    } else if (!state.projects.some((p) => p.folder_id === state.projectId)) {
      state.projectId = state.projects[0]?.folder_id || null;
    }

    const sel = $("#ros-prj-select");
    sel.innerHTML = state.projects
      .map(
        (p) =>
          `<option value="${p.folder_id}" ${p.folder_id === state.projectId ? "selected" : ""}>${p.code} · ${escapeHtml(p.name)} (${p.element_count})</option>`
      )
      .join("");

    const hasPrj = Boolean(state.projectId);
    $("#ros-btn-rename-prj").disabled = !hasPrj;
    $("#ros-btn-dup-prj").disabled = !hasPrj;
    $("#ros-btn-del-prj").disabled = !hasPrj;
    $("#ros-btn-export-prj").disabled = !hasPrj;

    if (onProjectsChanged) {
      onProjectsChanged(
        state.projects.map((p) => p.folder_id),
        state.projectId,
        { selectActive: syncHostSelection }
      );
    }
  }

  async function refreshElements(keepCode = null, notifyHost = false) {
    if (!state.projectId) {
      state.elements = [];
      state.selectedCode = null;
      renderAll();
      return;
    }
    state.elements = await listElements(state.projectId, { forceRefresh: true });
    const filtered = getFiltered();
    if (keepCode && state.elements.some((e) => e.code === keepCode)) {
      state.selectedCode = keepCode;
    } else if (!filtered.some((e) => e.code === state.selectedCode)) {
      state.selectedCode = filtered[0]?.code || null;
    }
    renderAll();
    if (notifyHost && onElementsChanged) {
      onElementsChanged(state.projectId, state.elements);
    }
  }

  function getFiltered() {
    const q = state.search.trim().toLowerCase();
    return state.elements.filter((el) => {
      if (el.category !== state.category) return false;
      if (!q) return true;
      return (
        el.code.toLowerCase().includes(q) ||
        (el.alias || "").toLowerCase().includes(q) ||
        (el.name || "").toLowerCase().includes(q) ||
        (el.tags || []).some((t) => t.toLowerCase().includes(q))
      );
    });
  }

  function renderSidebar() {
    const sb = $("#ros-sidebar");
    const list = getFiltered();
    const catMeta = CATEGORIES.find((c) => c.id === state.category) || CATEGORIES[0];

    if (!list.length) {
      sb.innerHTML = `<div style="padding:24px;text-align:center;font-size:12px;opacity:.72;">No elements in <strong>${catMeta.label}</strong>.<br/>Click <strong>+ New</strong> above.</div>`;
      return;
    }

    sb.innerHTML = list
      .map((el) => {
        const active = el.code === state.selectedCode ? " active" : "";
        const ref0 = el.references && el.references[0];
        const thumb = ref0
          ? `<img class="ros-thumb-sm" src="${getAssetUrl(state.projectId, ref0.path, true)}" alt="${escapeHtml(el.alias || el.code)}" />`
          : `<div class="ros-thumb-sm">${catMeta.prefix}${el.category}</div>`;

        let subInfo = `${(el.references || []).length} img`;
        if (el.category === "KFR") {
          const hasStart = (el.references || []).some((r) => r.role === "firstframe" || r.role === "start_frame");
          const hasEnd = (el.references || []).some((r) => r.role === "lastframe" || r.role === "end_frame");
          subInfo = `firstframe ${hasStart ? "✓" : "—"} · lastframe ${hasEnd ? "✓" : "—"}`;
        }

        return `
          <div class="ros-el-card${active}" data-code="${el.code}">
            ${thumb}
            <div style="min-width:0;flex:1;">
              <div style="display:flex;justify-content:space-between;gap:6px;font-family:monospace;font-size:11px;">
                <strong style="color:#a5b4fc;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${el.prefix}${escapeHtml(el.alias || el.code)}</strong>
                <span style="opacity:.6;flex-shrink:0;">${el.code}</span>
              </div>
              <div style="font-size:12px;font-weight:600;margin-top:2px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${escapeHtml(el.name)}</div>
              <div style="font-size:11px;opacity:.68;margin-top:2px;">${subInfo}</div>
            </div>
          </div>
        `;
      })
      .join("");

    sb.querySelectorAll(".ros-el-card").forEach((card) => {
      card.addEventListener("click", () => {
        state.selectedCode = card.dataset.code;
        renderSidebar();
        renderDetail();
      });
    });
  }

  async function runAnalyze(el, refId, btnEl) {
    const origLabel = btnEl.textContent;
    btnEl.disabled = true;
    btnEl.textContent = "Analyzing...";
    setStatus(`Analyzing image ${refId || "(all)"} for ${el.alias || el.code} with CLIP...`);
    try {
      const clipHint = typeof getClipHint === "function" ? getClipHint() : null;
      const currentDesc = $("#f-desc").value;
      const res = await analyzeReference(state.projectId, el.code, {
        refId,
        existingDescription: currentDesc,
        clipHint,
        saveToElement: true,
      });
      $("#f-desc").value = res.merged_description || currentDesc;
      el.description = res.merged_description || currentDesc;
      setStatus(`✓ Description expanded and saved to ${el.code}.json`);
      await refreshElements(el.code, true);
    } catch (err) {
      setStatus(`Analysis error: ${err.message}`);
      alert(`Could not analyze image:\n${err.message}`);
    } finally {
      btnEl.disabled = false;
      btnEl.textContent = origLabel;
    }
  }

  function renderDetail() {
    const detail = $("#ros-detail");
    const el = state.elements.find((e) => e.code === state.selectedCode);
    const catMeta = CATEGORIES.find((c) => c.id === state.category) || CATEGORIES[0];
    if (!el) {
      detail.innerHTML = `<div style="padding:32px;text-align:center;opacity:.75;font-size:13px;">Select an element on the left sidebar or click <strong>+ New</strong> in <strong>${catMeta.label}</strong>.</div>`;
      return;
    }

    const isVisual = state.viewMode === "visual";
    const callToken = `${el.prefix}${el.alias || el.code}`;

    detail.innerHTML = `
      <div class="ros-row" style="justify-content:space-between;border-bottom:1px solid var(--border-color,#2f3344);padding-bottom:10px;">
        <div class="ros-row">
          <span class="ros-badge">${escapeHtml(callToken)}</span>
          <span class="ros-badge-muted" title="Immutable internal code">${el.code}</span>
          <strong style="font-size:14px;">${escapeHtml(el.name)}</strong>
        </div>
        <div class="ros-row">
          <button id="ros-mode-visual" class="ros-btn ${isVisual ? "ros-btn-primary" : ""}">Visual Editor</button>
          <button id="ros-mode-json" class="ros-btn ${!isVisual ? "ros-btn-primary" : ""}">Raw JSON</button>
          <button id="ros-copy-token" class="ros-btn">Copy ${escapeHtml(callToken)}</button>
          <a class="ros-btn" style="text-decoration:none;" download="${el.code}.json" href="${getExportElementUrl(state.projectId, el.code, "json")}">↑ .json</a>
          <a class="ros-btn" style="text-decoration:none;" download="${el.code}.ros.zip" href="${getExportElementUrl(state.projectId, el.code, "zip")}">↑ .ros.zip</a>
        </div>
      </div>
      <div id="ros-detail-body"></div>
    `;

    $("#ros-mode-visual").addEventListener("click", () => {
      state.viewMode = "visual";
      renderDetail();
    });
    $("#ros-mode-json").addEventListener("click", () => {
      state.viewMode = "json";
      renderDetail();
    });
    $("#ros-copy-token").addEventListener("click", () => {
      navigator.clipboard?.writeText(callToken).catch(() => {});
      setStatus(`Copied to clipboard: ${callToken}`);
    });

    const body = $("#ros-detail-body");
    if (!isVisual) {
      body.innerHTML = `<pre class="ros-json-pre">${escapeHtml(JSON.stringify(el, null, 2))}</pre>`;
      return;
    }

    const refs = el.references || [];
    const isKfr = el.category === "KFR";

    body.innerHTML = `
      <div style="display:flex;flex-direction:column;gap:12px;">
        <div class="ros-grid-3">
          <div>
            <label class="ros-label">Invoke alias (${el.prefix}alias)</label>
            <input id="f-alias" class="ros-input" style="font-family:monospace;font-weight:600;" value="${escapeHtml(el.alias)}" />
          </div>
          <div>
            <label class="ros-label">Display name</label>
            <input id="f-name" class="ros-input" value="${escapeHtml(el.name)}" />
          </div>
          <div>
            <label class="ros-label">Immutable code (internal ID)</label>
            <input class="ros-input" value="${el.code}" readonly style="opacity:.65;font-family:monospace;" />
          </div>
        </div>

        <div>
          <div class="ros-row" style="justify-content:space-between;margin-bottom:4px;">
            <label class="ros-label" style="margin:0;">${
              isKfr
                ? "Story description (supports colorized @ / + and '/' Dial; in Story mode replaces node prompt)"
                : "Creative / visual description (supports nested colorized @ / + and '/' Dial)"
            }</label>
            <div class="ros-row" style="gap:5px;">
              <button id="ros-btn-undo-desc" class="ros-btn" style="display:none;padding:3px 8px;font-size:11px;">↩ Undo</button>
              <button id="ros-btn-expand-desc" class="ros-btn ros-btn-accent" style="padding:3px 9px;font-size:11px;" title="Expand and enrich this description using the connected CLIP while preserving @ and +">✨ Expand text</button>
            </div>
          </div>
          <div style="position:relative;">
            <textarea id="f-desc" class="ros-textarea" rows="4">${escapeHtml(el.description)}</textarea>
          </div>
        </div>

        <div class="ros-grid-2">
          <div>
            <label class="ros-label">What to avoid (avoid — optional)</label>
            <input id="f-avoid" class="ros-input" value="${escapeHtml(el.avoid || "")}" />
          </div>
          <div>
            <label class="ros-label">Audio notes (audio_notes — optional)</label>
            <input id="f-audio" class="ros-input" value="${escapeHtml(el.audio_notes || "")}" />
          </div>
        </div>

        <div>
          <label class="ros-label">Tags (comma-separated)</label>
          <input id="f-tags" class="ros-input" value="${escapeHtml((el.tags || []).join(", "))}" />
        </div>

        <div id="ros-media-section" style="border-top:1px solid var(--border-color,#2f3344);padding-top:10px;"></div>

        <div class="ros-row" style="justify-content:space-between;border-top:1px solid var(--border-color,#2f3344);padding-top:10px;">
          <button id="ros-btn-delete-el" class="ros-btn ros-btn-danger">Delete ${el.code}</button>
          <button id="ros-btn-save-el" class="ros-btn ros-btn-primary">Save changes</button>
        </div>
      </div>
    `;

    const mediaSection = $("#ros-media-section");

    // UI-03: Attach live category colors, @/+ autocomplete, and '/' Radial Dial to #f-desc
    const descTa = $("#f-desc");
    if (descTa) {
      const getPid = () => state.projectId;
      attachPromptHighlighter(descTa, getPid);
      attachAutocomplete(descTa, getPid);
      attachSlashDial(descTa, getPid);
    }

    // UI-07: "Expand text" AI description enhancer + instant Undo
    let previousDescBeforeExpand = null;
    const expandBtn = $("#ros-btn-expand-desc");
    const undoBtn = $("#ros-btn-undo-desc");
    if (expandBtn && descTa) {
      expandBtn.addEventListener("click", async () => {
        const current = descTa.value.trim();
        if (!current) {
          alert("Write a brief idea in the description first before clicking 'Expand text'.");
          return;
        }
        const origLabel = expandBtn.textContent;
        expandBtn.disabled = true;
        expandBtn.textContent = "Expanding...";
        setStatus(`Expanding text for ${el.alias || el.code} with CLIP...`);
        try {
          previousDescBeforeExpand = descTa.value;
          const clipHint = typeof getClipHint === "function" ? getClipHint() : null;
          const res = await enhanceDescription(state.projectId, el.code, {
            text: current,
            clipHint,
            saveToElement: false,
          });
          descTa.value = res.expanded_text || current;
          descTa.dispatchEvent(new Event("input", { bubbles: true }));
          if (undoBtn) undoBtn.style.display = "inline-block";
          setStatus(`✓ Text expanded (click Save changes to persist or ↩ Undo)`);
        } catch (err) {
          setStatus(`Error expanding text: ${err.message}`);
          alert(`Could not expand text:\n${err.message}`);
        } finally {
          expandBtn.disabled = false;
          expandBtn.textContent = origLabel;
        }
      });
    }
    if (undoBtn && descTa) {
      undoBtn.addEventListener("click", () => {
        if (previousDescBeforeExpand !== null) {
          descTa.value = previousDescBeforeExpand;
          descTa.dispatchEvent(new Event("input", { bubbles: true }));
          undoBtn.style.display = "none";
          setStatus("Description restored to previous text.");
        }
      });
    }

    if (isKfr) {
      // Dedicated firstframe / lastframe 2-slot visual editor (sent at batch[0] & batch[1] / ref_image_1 & 2)
      const startRef = refs.find((r) => r.role === "firstframe" || r.role === "start_frame") || null;
      const endRef = refs.find((r) => r.role === "lastframe" || r.role === "end_frame") || null;

      const renderSlotCard = (title, badge, role, refObj) => `
        <div class="ros-kfr-slot">
          <div class="ros-row" style="justify-content:space-between;">
            <strong style="font-size:12px;">${title}</strong>
            <span class="ros-badge-muted">${badge}</span>
          </div>
          <div class="ros-kfr-preview">
            ${
              refObj
                ? `<img src="${getAssetUrl(state.projectId, refObj.path, false)}" alt="${role}" />`
                : `<span>No image (${role})</span>`
            }
          </div>
          <div class="ros-row" style="justify-content:space-between;">
            <label class="ros-btn ros-btn-primary" style="display:inline-block;">
              ${refObj ? "↻ Change image" : "+ Upload image"}
              <input class="kfr-upload" data-role="${role}" type="file" accept="image/*" style="display:none;" />
            </label>
            <div class="ros-row">
              ${
                refObj
                  ? `<button class="ros-btn ros-btn-accent kfr-analyze" data-ref-id="${refObj.id}">🔍 Analyze</button>
                     <button class="ros-btn ros-btn-danger kfr-del" data-ref-id="${refObj.id}">✕</button>`
                  : ""
              }
            </div>
          </div>
        </div>
      `;

      mediaSection.innerHTML = `
        <div class="ros-row" style="justify-content:space-between;margin-bottom:8px;">
          <div>
            <strong style="font-size:12px;">Story Images (firstframe ↔ lastframe)</strong>
            <div style="font-size:11px;opacity:.7;">When <strong>story_mode</strong> is active in <strong>ROS Story Hub</strong>, these two images are placed first in the batch and slots (<code>batch[0]=firstframe</code>, <code>batch[1]=lastframe</code>).</div>
          </div>
          ${
            startRef && endRef
              ? `<button id="ros-btn-analyze-all" class="ros-btn ros-btn-accent">🔍 Analyze both</button>`
              : ""
          }
        </div>
        <div class="ros-kfr-grid">
          ${renderSlotCard("▶ firstframe (Start)", "batch[0] · slot 1", "firstframe", startRef)}
          ${renderSlotCard("⏹ lastframe (End)", "batch[1] · slot 2", "lastframe", endRef)}
        </div>
      `;

      mediaSection.querySelectorAll(".kfr-upload").forEach((inp) => {
        inp.addEventListener("change", async (e) => {
          const file = e.target.files?.[0];
          if (!file) return;
          const role = inp.dataset.role;
          try {
            setStatus(`Uploading ${role} (${file.name})...`);
            await uploadReference(state.projectId, el.code, file, {
              role,
              caption: role === "firstframe" ? "firstframe" : "lastframe",
              replaceRole: true,
            });
            setStatus(`✓ ${role} updated in ${el.code}`);
            await refreshElements(el.code, true);
          } catch (err) {
            setStatus(`Upload error: ${err.message}`);
          }
        });
      });

      mediaSection.querySelectorAll(".kfr-del").forEach((btn) => {
        btn.addEventListener("click", async () => {
          await deleteReference(state.projectId, el.code, btn.dataset.refId);
          setStatus(`Frame removed from ${el.code}`);
          await refreshElements(el.code, true);
        });
      });

      mediaSection.querySelectorAll(".kfr-analyze").forEach((btn) => {
        btn.addEventListener("click", () => runAnalyze(el, btn.dataset.refId, btn));
      });

      const analyzeAllBtn = $("#ros-btn-analyze-all");
      if (analyzeAllBtn) {
        analyzeAllBtn.addEventListener("click", () => runAnalyze(el, "", analyzeAllBtn));
      }
    } else {
      // Standard multi-reference image gallery for CHR, ENV, OBJ, LIT, ANM, MOV, FRM, STY
      mediaSection.innerHTML = `
        <div class="ros-row" style="justify-content:space-between;margin-bottom:8px;">
          <div>
            <strong style="font-size:12px;">Visual References (assets/${el.code}/)</strong>
            <div style="font-size:11px;opacity:.7;">The first image (★ Thumbnail) appears in the left sidebar and @ / + autocomplete. Click 🔍 Analyze to describe it with the connected CLIP and append to the description.</div>
          </div>
          <div class="ros-row">
            ${
              refs.length > 1
                ? `<button id="ros-btn-analyze-all" class="ros-btn ros-btn-accent">🔍 Analyze all (${refs.length})</button>`
                : ""
            }
            <label class="ros-btn" style="display:inline-block;">
              + Upload image
              <input id="f-upload" type="file" accept="image/*" style="display:none;" />
            </label>
          </div>
        </div>
        <div id="ros-ref-grid" class="ros-ref-grid"></div>
      `;

      const refGrid = $("#ros-ref-grid");
      if (!refs.length) {
        refGrid.innerHTML = `<div style="font-size:12px;opacity:.65;padding:10px;">No reference images yet.</div>`;
      } else {
        refGrid.innerHTML = refs
          .map(
            (r, i) => `
          <div class="ros-ref-card">
            <img class="ros-ref-img" src="${getAssetUrl(state.projectId, r.path, true)}" alt="${escapeHtml(r.id)}" />
            <div style="flex:1;min-width:0;display:flex;flex-direction:column;gap:6px;">
              <div class="ros-row" style="justify-content:space-between;">
                <select class="ros-select r-role" data-idx="${i}" style="padding:3px 6px;">
                  ${ROLES.map((role) => `<option value="${role}" ${r.role === role ? "selected" : ""}>${role}</option>`).join("")}
                </select>
                <div class="ros-row" style="gap:4px;">
                  ${
                    i === 0
                      ? `<span class="ros-badge" title="Used as main thumbnail and primary reference">★ Thumbnail</span>`
                      : `<button class="ros-btn r-primary" data-idx="${i}" style="padding:2px 6px;font-size:11px;" title="Set as main thumbnail">☆ Primary</button>`
                  }
                  <button class="ros-btn ros-btn-danger r-del" data-ref-id="${r.id}" style="padding:2px 6px;">✕</button>
                </div>
              </div>
              <input class="ros-input r-caption" data-idx="${i}" value="${escapeHtml(r.caption || "")}" placeholder="Image caption..." style="padding:4px 6px;" />
              <div class="ros-row" style="font-size:11px;justify-content:space-between;">
                <div class="ros-row" style="flex:1;gap:5px;">
                  <span>Weight:</span>
                  <input class="r-weight" data-idx="${i}" type="range" min="0.2" max="1.5" step="0.05" value="${r.weight}" style="flex:1;" />
                  <span class="r-wlabel" style="font-family:monospace;">${Number(r.weight).toFixed(2)}</span>
                </div>
                <button class="ros-btn ros-btn-accent r-analyze" data-ref-id="${r.id}" style="padding:3px 8px;font-size:11px;">🔍 Analyze</button>
              </div>
            </div>
          </div>
        `
          )
          .join("");

        refGrid.querySelectorAll(".r-role").forEach((s) =>
          s.addEventListener("change", (e) => (el.references[+e.target.dataset.idx].role = e.target.value))
        );
        refGrid.querySelectorAll(".r-caption").forEach((inp) =>
          inp.addEventListener("input", (e) => (el.references[+e.target.dataset.idx].caption = e.target.value))
        );
        refGrid.querySelectorAll(".r-weight").forEach((rng) =>
          rng.addEventListener("input", (e) => {
            const val = parseFloat(e.target.value);
            el.references[+e.target.dataset.idx].weight = val;
            e.target.nextElementSibling.textContent = val.toFixed(2);
          })
        );

        refGrid.querySelectorAll(".r-primary").forEach((btn) =>
          btn.addEventListener("click", async () => {
            const idx = +btn.dataset.idx;
            if (idx > 0 && idx < el.references.length) {
              const [chosen] = el.references.splice(idx, 1);
              el.references.unshift(chosen);
              await saveElement(state.projectId, {
                code: el.code,
                category: el.category,
                alias: $("#f-alias").value.trim(),
                name: $("#f-name").value.trim(),
                description: $("#f-desc").value.trim(),
                avoid: $("#f-avoid").value.trim(),
                audio_notes: $("#f-audio").value.trim(),
                tags: $("#f-tags")
                  .value.split(",")
                  .map((t) => t.trim())
                  .filter(Boolean),
                references: el.references,
              });
              setStatus(`Primary thumbnail updated for ${el.code}`);
              await refreshElements(el.code, true);
            }
          })
        );

        refGrid.querySelectorAll(".r-del").forEach((btn) =>
          btn.addEventListener("click", async () => {
            await deleteReference(state.projectId, el.code, btn.dataset.refId);
            setStatus(`Reference deleted from ${el.code}`);
            await refreshElements(el.code, true);
          })
        );

        refGrid.querySelectorAll(".r-analyze").forEach((btn) =>
          btn.addEventListener("click", () => runAnalyze(el, btn.dataset.refId, btn))
        );
      }

      const analyzeAllBtn = $("#ros-btn-analyze-all");
      if (analyzeAllBtn) {
        analyzeAllBtn.addEventListener("click", () => runAnalyze(el, "", analyzeAllBtn));
      }

      $("#f-upload").addEventListener("change", async (e) => {
        const file = e.target.files?.[0];
        if (!file) return;
        try {
          setStatus(`Uploading ${file.name}...`);
          await uploadReference(state.projectId, el.code, file);
          setStatus(`Image added to ${el.alias || el.code}`);
          await refreshElements(el.code, true);
        } catch (err) {
          setStatus(`Upload error: ${err.message}`);
        }
      });
    }

    $("#ros-btn-save-el").addEventListener("click", async () => {
      try {
        const updatedPayload = {
          code: el.code,
          category: el.category,
          alias: $("#f-alias").value.trim(),
          name: $("#f-name").value.trim(),
          description: $("#f-desc").value.trim(),
          avoid: $("#f-avoid").value.trim(),
          audio_notes: $("#f-audio").value.trim(),
          tags: $("#f-tags")
            .value.split(",")
            .map((t) => t.trim())
            .filter(Boolean),
          references: el.references || [],
        };
        const saved = await saveElement(state.projectId, updatedPayload);
        setStatus(`Saved ${saved.prefix}${saved.alias} (${saved.code}.json)`);
        await refreshElements(saved.code, true);
      } catch (err) {
        setStatus(`Error saving: ${err.message}`);
      }
    });

    $("#ros-btn-delete-el").addEventListener("click", async () => {
      if (!confirm(`Delete ${el.prefix}${el.alias} (${el.code}) and its references?`)) return;
      try {
        await deleteElement(state.projectId, el.code);
        setStatus(`Deleted ${el.code}`);
        await refreshProjects(state.projectId);
        await refreshElements(null, true);
      } catch (err) {
        setStatus(`Error: ${err.message}`);
      }
    });
  }

  function renderAll() {
    updateCategoryCountsAndSelection();
    renderSidebar();
    renderDetail();
  }

  // Project controls
  $("#ros-prj-select").addEventListener("change", async (e) => {
    state.projectId = e.target.value;
    if (onProjectsChanged) {
      onProjectsChanged(
        state.projects.map((p) => p.folder_id),
        state.projectId,
        { selectActive: true }
      );
    }
    await refreshElements(null, true);
    setStatus(`Active project: ${state.projectId}`);
  });

  $("#ros-btn-rename-prj").addEventListener("click", async () => {
    const current = state.projects.find((p) => p.folder_id === state.projectId);
    if (!current) return;
    const newName = prompt("New project name:", current.name);
    if (!newName || !newName.trim()) return;
    const newDesc = prompt("Project description (optional):", current.description || "");
    try {
      const updated = await updateProject(state.projectId, {
        name: newName.trim(),
        description: newDesc !== null ? newDesc.trim() : current.description,
      });
      await refreshProjects(updated.folder_id, true);
      setStatus(`Project renamed to: ${updated.name}`);
    } catch (err) {
      setStatus(`Error renaming: ${err.message}`);
    }
  });

  $("#ros-btn-dup-prj").addEventListener("click", async () => {
    const current = state.projects.find((p) => p.folder_id === state.projectId);
    if (!current) return;
    const dupName = prompt("Name for duplicated project:", `${current.name} (Copy)`);
    if (dupName === null) return;
    try {
      setStatus(`Duplicating ${current.code}...`);
      const cloned = await duplicateProject(state.projectId, dupName.trim());
      await refreshProjects(cloned.folder_id, true);
      await refreshElements(null, true);
      setStatus(`✓ Project duplicated: ${cloned.code} · ${cloned.name}`);
    } catch (err) {
      setStatus(`Error duplicating: ${err.message}`);
      alert(`Error duplicating project: ${err.message}`);
    }
  });

  $("#ros-btn-del-prj").addEventListener("click", async () => {
    const current = state.projects.find((p) => p.folder_id === state.projectId);
    if (!current) return;
    const ok = confirm(
      `Permanently delete project "${current.name}" (${current.code}) with its ${current.element_count} elements and all images?`
    );
    if (!ok) return;
    try {
      await deleteProject(state.projectId);
      setStatus(`Project deleted: ${current.code}`);
      await refreshProjects();
      await refreshElements(null, true);
    } catch (err) {
      setStatus(`Error deleting: ${err.message}`);
      alert(`Error deleting project: ${err.message}`);
    }
  });

  $("#ros-btn-new-prj").addEventListener("click", async () => {
    const name = prompt("New project name:");
    if (!name || !name.trim()) return;
    const desc = prompt("Brief description (optional):") || "";
    try {
      const prj = await createProject(name.trim(), desc.trim());
      await refreshProjects(prj.folder_id, true);
      await refreshElements(null, true);
      setStatus(`Project created: ${prj.code} (${prj.name})`);
    } catch (err) {
      setStatus(`Error: ${err.message}`);
    }
  });

  $("#ros-btn-open-folder").addEventListener("click", async () => {
    try {
      const res = await openStorageFolder(state.projectId || "");
      setStatus(`📂 Folder opened: ${res.path}`);
    } catch (err) {
      setStatus(`Error opening folder: ${err.message}`);
      alert(`Could not open folder:\n${err.message}`);
    }
  });

  $("#ros-btn-new-el").addEventListener("click", async () => {
    if (!state.projectId) {
      alert("Create or select a project first.");
      return;
    }
    try {
      const catMeta = CATEGORIES.find((c) => c.id === state.category);
      const saved = await saveElement(state.projectId, {
        category: state.category,
        name: state.category === "KFR" ? "New Scene / Frame" : `New ${catMeta?.label || state.category}`,
        description: "",
        avoid: "",
        audio_notes: "",
        tags: [],
        references: [],
      });
      await refreshProjects(state.projectId);
      await refreshElements(saved.code, true);
      setStatus(`Created ${saved.prefix}${saved.alias} (${saved.code})`);
    } catch (err) {
      setStatus(`Error: ${err.message}`);
    }
  });

  $("#ros-search").addEventListener("input", (e) => {
    state.search = e.target.value;
    renderSidebar();
  });

  $("#ros-btn-export-prj").addEventListener("click", () => {
    if (!state.projectId) return;
    window.open(getExportProjectUrl(state.projectId), "_blank");
  });

  // Import dialog
  $("#ros-btn-import").addEventListener("click", () => {
    const imp = document.createElement("div");
    imp.className = "ros-overlay";
    imp.style.zIndex = "10060";
    imp.innerHTML = `
      <div class="ros-modal" style="width:min(520px,92vw);height:auto;">
        <div class="ros-header">
          <strong>Import Element or Project (DAT-05)</strong>
          <button id="imp-close" class="ros-btn">✕</button>
        </div>
        <div style="padding:14px;display:flex;flex-direction:column;gap:10px;font-size:12px;">
          <div>
            <label class="ros-label">Import type</label>
            <select id="imp-kind" class="ros-select" style="width:100%;">
              <option value="project_zip" selected>Full project (.ros-project.zip)</option>
              <option value="element_file">Element file (.json or .ros.zip) into current project</option>
              <option value="element_json_text">Paste element JSON</option>
            </select>
          </div>
          <div id="imp-file-wrap">
            <label class="ros-label">Select file</label>
            <input id="imp-file" type="file" accept=".json,.zip" class="ros-input" />
          </div>
          <div id="imp-text-wrap" style="display:none;">
            <label class="ros-label">JSON content</label>
            <textarea id="imp-text" class="ros-textarea" rows="6" placeholder='{"category":"CHR","alias":"aria","name":"Aria","description":"..."}'></textarea>
          </div>
          <div>
            <label class="ros-label">If code already exists</label>
            <select id="imp-policy" class="ros-select" style="width:100%;">
              <option value="renumber">Auto-renumber (safe)</option>
              <option value="overwrite">Overwrite existing</option>
            </select>
          </div>
          <div class="ros-row" style="justify-content:flex-end;">
            <button id="imp-cancel" class="ros-btn">Cancel</button>
            <button id="imp-go" class="ros-btn ros-btn-primary">Import</button>
          </div>
        </div>
      </div>
    `;
    document.body.appendChild(imp);

    const kindSel = imp.querySelector("#imp-kind");
    kindSel.addEventListener("change", () => {
      const isText = kindSel.value === "element_json_text";
      imp.querySelector("#imp-file-wrap").style.display = isText ? "none" : "block";
      imp.querySelector("#imp-text-wrap").style.display = isText ? "block" : "none";
    });
    imp.querySelector("#imp-close").addEventListener("click", () => imp.remove());
    imp.querySelector("#imp-cancel").addEventListener("click", () => imp.remove());

    imp.querySelector("#imp-go").addEventListener("click", async () => {
      const policy = imp.querySelector("#imp-policy").value;
      try {
        if (kindSel.value === "element_json_text") {
          const parsed = JSON.parse(imp.querySelector("#imp-text").value);
          const rep = await importElementJsonPayload(state.projectId, parsed, policy);
          setStatus(`Imported ${rep.imported_count} element(s): ${rep.imported_codes.join(", ")}`);
          await refreshProjects(state.projectId);
          await refreshElements(rep.imported_codes[0], true);
        } else if (kindSel.value === "element_file") {
          const file = imp.querySelector("#imp-file").files?.[0];
          if (!file) throw new Error("Select a .json or .ros.zip file");
          const rep = await importElementFile(state.projectId, file, policy);
          setStatus(`Imported ${rep.imported_count} element(s): ${rep.imported_codes.join(", ")}`);
          await refreshProjects(state.projectId);
          await refreshElements(rep.imported_codes[0], true);
        } else {
          const file = imp.querySelector("#imp-file").files?.[0];
          if (!file) throw new Error("Select a .ros-project.zip file");
          const rep = await importProjectZipFile(file, policy);
          const newPid = rep.project?.folder_id;
          setStatus(`Project imported: ${rep.project?.code} (${rep.imported_count} elements)`);
          await refreshProjects(newPid, true);
          await refreshElements(null, true);
        }
        imp.remove();
      } catch (err) {
        alert(`Import error: ${err.message}`);
      }
    });
  });

  $("#ros-btn-close").addEventListener("click", closeModal);
  overlay.addEventListener("click", (e) => {
    if (e.target === overlay) closeModal();
  });

  buildCategoryCoverFlowCards();
  layoutCoverFlowAt(0);
  await refreshProjects(initialProjectId);
  await refreshElements();
}

export const openStoryBibleManager = openStoryRawManager;

function escapeHtml(str) {
  return String(str || "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}
