/**
 * UI-05: Radial Dial with '/' trigger & rapid numeric shortcuts (e.g. / + 2 + 2)
 * plus reusable Category Radial Picker for right-click quick capture (UI-04A / UI-04B).
 *
 * Category Shortcut Mapping:
 *   1 = Characters (@CHR)     6 = Lighting (+LIT)
 *   2 = Environments (@ENV)   7 = Animation (+ANM)
 *   3 = Objects (@OBJ)        8 = Movement (+MOV)
 *   4 = Story/Frames (@KFR)   9 = Framing (+FRM)
 *   5 = Expressions (+EXP)    0 = Visual Style (+STY)
 */

import { getAssetUrl, listElements, listProjects } from "./ros_api.js";
import { CATEGORY_COLORS } from "./ros_highlighter.js";

export const DIAL_CATEGORIES = [
  { key: "1", id: "CHR", label: "Characters", prefix: "@", color: CATEGORY_COLORS.CHR.fg },
  { key: "2", id: "ENV", label: "Environments", prefix: "@", color: CATEGORY_COLORS.ENV.fg },
  { key: "3", id: "OBJ", label: "Objects", prefix: "@", color: CATEGORY_COLORS.OBJ.fg },
  { key: "4", id: "KFR", label: "Story", prefix: "@", color: CATEGORY_COLORS.KFR.fg },
  { key: "5", id: "EXP", label: "Expressions", prefix: "+", color: CATEGORY_COLORS.EXP.fg },
  { key: "6", id: "LIT", label: "Lighting", prefix: "+", color: CATEGORY_COLORS.LIT.fg },
  { key: "7", id: "ANM", label: "Animation", prefix: "+", color: CATEGORY_COLORS.ANM.fg },
  { key: "8", id: "MOV", label: "Movement", prefix: "+", color: CATEGORY_COLORS.MOV.fg },
  { key: "9", id: "FRM", label: "Framing", prefix: "+", color: CATEGORY_COLORS.FRM.fg },
  { key: "0", id: "STY", label: "Style", prefix: "+", color: CATEGORY_COLORS.STY.fg },
];

const STYLE_ID = "ros-radial-dial-styles";

function getMiniIcon(catId, color) {
  const map = {
    CHR: `<circle cx="16" cy="10" r="4.5" fill="${color}"/><path d="M7 24 C7 18 25 18 25 24" fill="${color}" opacity=".75"/>`,
    ENV: `<rect x="5" y="12" width="6" height="12" rx="1" fill="${color}" opacity=".5"/><rect x="12" y="7" width="7" height="17" rx="1" fill="${color}"/><path d="M19 24 L24 14 L29 24 Z" fill="${color}" opacity=".75"/>`,
    OBJ: `<polygon points="16,5 26,11 26,21 16,27 6,21 6,11" fill="${color}" opacity=".3" stroke="${color}" stroke-width="2"/>`,
    KFR: `<rect x="4" y="8" width="10" height="16" rx="2" fill="none" stroke="${color}" stroke-width="2"/><rect x="18" y="8" width="10" height="16" rx="2" fill="none" stroke="${color}" stroke-width="2"/><line x1="14" y1="16" x2="18" y2="16" stroke="${color}" stroke-width="2"/>`,
    EXP: `<circle cx="16" cy="16" r="10" fill="${color}" opacity=".2" stroke="${color}" stroke-width="2"/><path d="M11 19 Q16 23 21 19" fill="none" stroke="${color}" stroke-width="2" stroke-linecap="round"/><circle cx="12.5" cy="13" r="1.4" fill="${color}"/><circle cx="19.5" cy="13" r="1.4" fill="${color}"/>`,
    LIT: `<circle cx="20" cy="10" r="4.5" fill="${color}"/><polygon points="20,10 5,25 19,25" fill="${color}" opacity=".45"/>`,
    ANM: `<circle cx="10" cy="19" r="4" fill="${color}" opacity=".35"/><circle cx="16" cy="16" r="4.5" fill="${color}" opacity=".65"/><circle cx="22" cy="12" r="5" fill="${color}"/>`,
    MOV: `<path d="M6 22 Q16 8 26 14" fill="none" stroke="${color}" stroke-width="2.5" stroke-linecap="round"/><polygon points="28,15 22,11 23,18" fill="${color}"/>`,
    FRM: `<rect x="5" y="7" width="22" height="18" rx="2" fill="none" stroke="${color}" stroke-width="2"/><line x1="12.5" y1="7" x2="12.5" y2="25" stroke="${color}" opacity=".5"/><line x1="19.5" y1="7" x2="19.5" y2="25" stroke="${color}" opacity=".5"/>`,
    STY: `<rect x="5" y="8" width="6" height="16" rx="1.5" fill="#818cf8"/><rect x="13" y="8" width="6" height="16" rx="1.5" fill="#34d399"/><rect x="21" y="8" width="6" height="16" rx="1.5" fill="${color}"/>`,
  };
  return `<svg viewBox="0 0 32 32" width="22" height="22" xmlns="http://www.w3.org/2000/svg">${map[catId] || map.OBJ}</svg>`;
}

function ensureStyles() {
  if (document.getElementById(STYLE_ID)) return;
  const style = document.createElement("style");
  style.id = STYLE_ID;
  style.textContent = `
    .ros-dial-backdrop {
      position: fixed; inset: 0; z-index: 999990;
      background: rgba(8, 10, 16, 0.35);
      backdrop-filter: blur(2px);
    }
    .ros-dial-ring {
      position: fixed; z-index: 999995;
      width: 340px; height: 340px;
      transform: translate(-50%, -50%);
      pointer-events: none;
      font-family: system-ui, -apple-system, sans-serif;
    }
    .ros-dial-center {
      position: absolute; left: 50%; top: 50%;
      transform: translate(-50%, -50%);
      width: 108px; height: 108px;
      border-radius: 999px;
      background: rgba(20, 22, 32, 0.96);
      border: 2px solid #6366f1;
      box-shadow: 0 12px 32px rgba(0, 0, 0, 0.65);
      display: flex; flex-direction: column; align-items: center; justify-content: center;
      text-align: center; padding: 6px;
      color: #eceef5; pointer-events: auto;
    }
    .ros-dial-node {
      position: absolute; left: 50%; top: 50%;
      width: 78px; height: 64px;
      margin-left: -39px; margin-top: -32px;
      border-radius: 11px;
      background: rgba(23, 26, 36, 0.96);
      border: 1px solid #3b3f52;
      box-shadow: 0 8px 20px rgba(0, 0, 0, 0.55);
      display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 2px;
      cursor: pointer; pointer-events: auto;
      color: #eceef5;
      transform: translate(var(--dx, 0px), var(--dy, 0px)) scale(1);
      transition: transform 0.16s cubic-bezier(0.22, 1, 0.36, 1), border-color 0.14s ease, box-shadow 0.14s ease;
    }
    .ros-dial-node:hover {
      transform: translate(var(--dx, 0px), var(--dy, 0px)) scale(1.16);
      border-color: #a5b4fc;
      box-shadow: 0 0 0 2px rgba(129, 140, 248, 0.55), 0 14px 28px rgba(0, 0, 0, 0.72);
      z-index: 10;
    }
    .ros-dial-key {
      position: absolute; top: -6px; left: -6px;
      width: 20px; height: 20px; border-radius: 999px;
      background: #4f46e5; color: #fff;
      font-family: monospace; font-size: 11px; font-weight: 800;
      display: flex; align-items: center; justify-content: center;
      border: 1.5px solid #191b22;
      box-shadow: 0 2px 6px rgba(0,0,0,0.5);
    }
    .ros-dial-lbl {
      font-size: 10px; font-weight: 700;
      white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 72px;
    }
    .ros-dial-subpanel {
      position: fixed; z-index: 999996;
      width: 390px; max-width: 92vw;
      background: var(--comfy-menu-bg, #191b22);
      color: var(--input-text, #eceef5);
      border: 1.5px solid #6366f1;
      border-radius: 12px;
      box-shadow: 0 18px 44px rgba(0, 0, 0, 0.72);
      overflow: hidden;
      font-family: system-ui, -apple-system, sans-serif;
    }
    .ros-dial-subhead {
      padding: 8px 12px;
      background: rgba(99, 102, 241, 0.16);
      border-bottom: 1px solid var(--border-color, #2f3344);
      display: flex; justify-content: space-between; align-items: center; gap: 8px;
      font-size: 12px;
    }
    .ros-dial-subitem {
      display: flex; align-items: center; gap: 10px;
      padding: 7px 11px; cursor: pointer;
      border-bottom: 1px solid rgba(255, 255, 255, 0.05);
      transition: transform 0.14s cubic-bezier(0.22, 1, 0.36, 1), background-color 0.14s ease;
      transform-origin: center center;
    }
    .ros-dial-subitem:hover {
      background: rgba(99, 102, 241, 0.28);
      transform: scale(1.025);
    }
    .ros-dial-num {
      width: 22px; height: 22px; border-radius: 6px;
      background: #4f46e5; color: #fff;
      font-family: monospace; font-size: 12px; font-weight: 800;
      display: flex; align-items: center; justify-content: center;
      flex-shrink: 0;
    }
    .ros-dial-thumb {
      width: 60px; height: 44px; border-radius: 6px; object-fit: cover;
      border: 1px solid var(--border-color, #3b3f52); background: #12141a; flex-shrink: 0;
      display: flex; align-items: center; justify-content: center;
      font-family: monospace; font-size: 11px; color: #9ca3af;
    }
  `;
  document.head.appendChild(style);
}

function clampCenter(x, y, radius = 180) {
  return {
    cx: Math.max(radius, Math.min(window.innerWidth - radius, x)),
    cy: Math.max(radius, Math.min(window.innerHeight - radius, y)),
  };
}

/**
 * Standalone 10-category Radial Picker (used by UI-04A right-click text & UI-04B right-click image).
 */
export function openCategoryRadialPicker({ x, y, title = "Choose Category", subtitle = "Press 1–9, 0 or click", onSelectCategory, onCancel = null }) {
  ensureStyles();
  const { cx, cy } = clampCenter(x ?? window.innerWidth / 2, y ?? window.innerHeight / 2, 185);

  const backdrop = document.createElement("div");
  backdrop.className = "ros-dial-backdrop";

  const ring = document.createElement("div");
  ring.className = "ros-dial-ring";
  ring.style.left = `${cx}px`;
  ring.style.top = `${cy}px`;

  const center = document.createElement("div");
  center.className = "ros-dial-center";
  center.innerHTML = `
    <div style="font-size:11px;font-weight:700;color:#a5b4fc;">${escapeHtml(title)}</div>
    <div style="font-size:10px;opacity:.75;margin-top:3px;">${escapeHtml(subtitle)}</div>
    <div style="font-size:10px;font-family:monospace;opacity:.55;margin-top:4px;">Esc cancel</div>
  `;
  ring.appendChild(center);

  const cleanup = () => {
    window.removeEventListener("keydown", onKey, true);
    backdrop.remove();
    ring.remove();
  };

  const pick = (cat) => {
    cleanup();
    onSelectCategory?.(cat);
  };

  const radius = 128;
  DIAL_CATEGORIES.forEach((cat, idx) => {
    const angle = (idx / DIAL_CATEGORIES.length) * Math.PI * 2 - Math.PI / 2;
    const dx = Math.cos(angle) * radius;
    const dy = Math.sin(angle) * radius;

    const btn = document.createElement("div");
    btn.className = "ros-dial-node";
    btn.style.setProperty("--dx", `${dx.toFixed(1)}px`);
    btn.style.setProperty("--dy", `${dy.toFixed(1)}px`);
    btn.innerHTML = `
      <span class="ros-dial-key" style="background:${cat.color};color:#0f1117;">${cat.key}</span>
      ${getMiniIcon(cat.id, cat.color)}
      <span class="ros-dial-lbl">${cat.label}</span>
    `;
    btn.addEventListener("mousedown", (e) => {
      e.preventDefault();
      e.stopPropagation();
      pick(cat);
    });
    ring.appendChild(btn);
  });

  const onKey = (e) => {
    if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      cleanup();
      onCancel?.();
      return;
    }
    const found = DIAL_CATEGORIES.find((c) => c.key === e.key);
    if (found) {
      e.preventDefault();
      e.stopPropagation();
      pick(found);
    }
  };

  backdrop.addEventListener("mousedown", (e) => {
    e.preventDefault();
    cleanup();
    onCancel?.();
  });
  window.addEventListener("keydown", onKey, true);

  document.body.appendChild(backdrop);
  document.body.appendChild(ring);
  return cleanup;
}

function setTextareaValueReactive(textarea, newValue, syncWidgetFn) {
  const proto = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, "value");
  if (proto && proto.set) {
    proto.set.call(textarea, newValue);
  } else {
    textarea.value = newValue;
  }
  if (typeof syncWidgetFn === "function") {
    syncWidgetFn(newValue);
  }
  textarea.dispatchEvent(new InputEvent("input", { bubbles: true, inputType: "insertText", data: newValue }));
  textarea.dispatchEvent(new Event("change", { bubbles: true }));
}

/**
 * Attach '/' Slash Radial Dial to a textarea so pressing '/' -> [1..0] -> [1..9]
 * inserts @alias / +alias instantaneously without leaving the keyboard.
 */
export function attachSlashDial(textarea, getProjectId, syncWidgetFn = null) {
  if (!textarea) return null;
  if (textarea._rosSlashDialController) {
    textarea._rosSlashDialController.updateResolvers(getProjectId, syncWidgetFn);
    return textarea._rosSlashDialController;
  }

  ensureStyles();
  let resolveProjectId = getProjectId;
  let syncWidget = syncWidgetFn;
  let activeCleanup = null;

  function closeDial() {
    if (activeCleanup) {
      activeCleanup();
      activeCleanup = null;
    }
  }

  function insertElementToken(el, slashPos) {
    const curPos = typeof textarea.selectionStart === "number" ? textarea.selectionStart : textarea.value.length;
    const before = textarea.value.slice(0, slashPos);
    const after = textarea.value.slice(curPos);
    const token = `${el.prefix}${el.alias || el.code} `;
    const nextVal = before + token + after;
    const nextPos = before.length + token.length;

    setTextareaValueReactive(textarea, nextVal, syncWidget);
    textarea.focus();
    try {
      textarea.setSelectionRange(nextPos, nextPos);
    } catch {
      // ignore
    }
  }

  async function openSublistStage(cat, slashPos, anchorX, anchorY) {
    let projectId = resolveProjectId ? resolveProjectId() : "";
    if (!projectId) {
      const prjs = await listProjects().catch(() => []);
      projectId = prjs[0]?.folder_id || "";
    }
    const allElements = projectId ? await listElements(projectId).catch(() => []) : [];
    const items = allElements.filter((e) => e.category === cat.id);

    let page = 0;
    const pageSize = 9;
    const totalPages = Math.max(1, Math.ceil(items.length / pageSize));

    const backdrop = document.createElement("div");
    backdrop.className = "ros-dial-backdrop";

    const panel = document.createElement("div");
    panel.className = "ros-dial-subpanel";
    const left = Math.max(12, Math.min(window.innerWidth - 404, anchorX - 195));
    const top = Math.max(12, Math.min(window.innerHeight - 380, anchorY - 90));
    panel.style.left = `${left}px`;
    panel.style.top = `${top}px`;

    const cleanup = () => {
      window.removeEventListener("keydown", onSubKey, true);
      backdrop.remove();
      panel.remove();
      activeCleanup = null;
    };
    activeCleanup = cleanup;

    const renderPage = () => {
      const slice = items.slice(page * pageSize, (page + 1) * pageSize);
      const pageHint = totalPages > 1 ? ` · Pg ${page + 1}/${totalPages} (← →)` : "";
      panel.innerHTML = `
        <div class="ros-dial-subhead">
          <div style="display:flex;align-items:center;gap:7px;">
            <span style="font-family:monospace;font-weight:800;color:${cat.color};">${cat.prefix}${cat.id}</span>
            <strong>${cat.label}</strong>
          </div>
          <span style="font-family:monospace;font-size:11px;opacity:.75;">Press 1–${Math.max(1, slice.length)}${pageHint} · Backspace back</span>
        </div>
        <div id="ros-dial-subitems" style="max-height:380px;overflow-y:auto;"></div>
      `;

      const listBox = panel.querySelector("#ros-dial-subitems");
      if (!slice.length) {
        listBox.innerHTML = `<div style="padding:16px;font-size:12px;opacity:.75;text-align:center;">No elements in <strong>${cat.label}</strong>. Create them in Story Raw Manager.</div>`;
        return;
      }

      slice.forEach((el, idx) => {
        const num = idx + 1;
        const row = document.createElement("div");
        row.className = "ros-dial-subitem";
        const ref0 = el.references && el.references[0];
        const thumbHtml = ref0
          ? `<img class="ros-dial-thumb" src="${getAssetUrl(projectId, ref0.path, true)}" alt="${escapeHtml(el.alias)}" />`
          : `<div class="ros-dial-thumb">${cat.prefix}${cat.id}</div>`;
        row.innerHTML = `
          <span class="ros-dial-num" style="background:${cat.color};color:#0f1117;">${num}</span>
          ${thumbHtml}
          <div style="min-width:0;flex:1;">
            <div style="display:flex;justify-content:space-between;gap:6px;">
              <strong style="font-family:monospace;color:${cat.color};font-size:12px;">${el.prefix}${escapeHtml(el.alias || el.code)}</strong>
              <span style="font-family:monospace;font-size:10px;opacity:.65;">${el.code}</span>
            </div>
            <div style="font-size:12px;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${escapeHtml(el.name)}</div>
            <div style="font-size:11px;opacity:.68;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${escapeHtml((el.description || "").slice(0, 68))}</div>
          </div>
        `;
        row.addEventListener("mousedown", (e) => {
          e.preventDefault();
          e.stopPropagation();
          cleanup();
          insertElementToken(el, slashPos);
        });
        listBox.appendChild(row);
      });
    };

    const onSubKey = (e) => {
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        cleanup();
        textarea.focus();
        return;
      }
      if (e.key === "Backspace") {
        e.preventDefault();
        e.stopPropagation();
        cleanup();
        openCategoryStage(slashPos, anchorX, anchorY);
        return;
      }
      if (e.key === "ArrowRight" && page < totalPages - 1) {
        e.preventDefault();
        e.stopPropagation();
        page++;
        renderPage();
        return;
      }
      if (e.key === "ArrowLeft" && page > 0) {
        e.preventDefault();
        e.stopPropagation();
        page--;
        renderPage();
        return;
      }
      if (/^[1-9]$/.test(e.key)) {
        const idx = page * pageSize + (parseInt(e.key, 10) - 1);
        if (idx >= 0 && idx < items.length) {
          e.preventDefault();
          e.stopPropagation();
          cleanup();
          insertElementToken(items[idx], slashPos);
        }
      }
    };

    backdrop.addEventListener("mousedown", (e) => {
      e.preventDefault();
      cleanup();
      textarea.focus();
    });

    renderPage();
    document.body.appendChild(backdrop);
    document.body.appendChild(panel);
    window.addEventListener("keydown", onSubKey, true);
  }

  function openCategoryStage(slashPos, anchorX, anchorY) {
    closeDial();
    activeCleanup = openCategoryRadialPicker({
      x: anchorX,
      y: anchorY,
      title: "Story Raw Dial",
      subtitle: "Press 1–9, 0",
      onSelectCategory: (cat) => {
        activeCleanup = null;
        openSublistStage(cat, slashPos, anchorX, anchorY);
      },
      onCancel: () => {
        activeCleanup = null;
        textarea.focus();
      },
    });
  }

  function onInput(e) {
    // Only trigger when user just typed '/'
    if (e && e.inputType && !e.inputType.startsWith("insert")) return;
    const pos = typeof textarea.selectionStart === "number" ? textarea.selectionStart : textarea.value.length;
    if (pos < 1 || textarea.value[pos - 1] !== "/") return;

    const prevChar = pos >= 2 ? textarea.value[pos - 2] : "";
    // Ignore URLs like http:// or paths like a/b
    if (prevChar && !/[\s(\["',;]/.test(prevChar)) return;

    const rect = textarea.getBoundingClientRect();
    const anchorX = rect.left + Math.min(rect.width / 2, 220);
    const anchorY = rect.top + Math.min(rect.height / 2, 140);
    openCategoryStage(pos - 1, anchorX, anchorY);
  }

  textarea.addEventListener("input", onInput);

  const controller = {
    closeDial,
    updateResolvers(nextGetProjectId, nextSyncWidget) {
      resolveProjectId = nextGetProjectId;
      syncWidget = nextSyncWidget;
    },
  };
  textarea._rosSlashDialController = controller;
  return controller;
}

function escapeHtml(str) {
  return String(str || "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}
