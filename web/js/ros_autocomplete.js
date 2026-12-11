/**
 * UI-01: Live semantic @ / + autocomplete popup for ROS_StoryHub prompt textarea.
 *   - '@' filters physical entities: CHR, ENV, OBJ
 *   - '+' filters artistic/cinematic modifiers: LIT, ANM, MOV, FRM, STY
 *
 * Compatible with Classic LiteGraph, ComfyUI Frontend v1, and Vue Nodes 2.0.
 */

import { getAssetUrl, listElements, listProjects } from "./ros_api.js";
import { CATEGORY_COLORS } from "./ros_highlighter.js";

const STYLE_ID = "ros-autocomplete-styles";

function ensureStyles() {
  if (document.getElementById(STYLE_ID)) return;
  const style = document.createElement("style");
  style.id = STYLE_ID;
  style.textContent = `
    .ros-ac-popup {
      position: fixed;
      z-index: 999999;
      width: 450px;
      max-width: 94vw;
      background: var(--comfy-menu-bg, #1e1f26);
      color: var(--input-text, #eceef5);
      border: 1px solid #6366f1;
      border-radius: 10px;
      box-shadow: 0 14px 36px rgba(0, 0, 0, 0.65);
      overflow: hidden;
      font-family: system-ui, -apple-system, sans-serif;
      font-size: 12px;
      pointer-events: auto;
    }
    .ros-ac-header {
      padding: 6px 10px;
      background: rgba(99, 102, 241, 0.14);
      border-bottom: 1px solid var(--border-color, #383b4a);
      display: flex;
      justify-content: space-between;
      align-items: center;
      font-size: 11px;
      color: var(--input-text, #d1d5db);
    }
    .ros-ac-list {
      max-height: 360px;
      overflow-y: auto;
    }
    .ros-ac-item {
      display: flex;
      align-items: center;
      gap: 11px;
      padding: 8px 10px;
      cursor: pointer;
      border-bottom: 1px solid rgba(255, 255, 255, 0.05);
    }
    .ros-ac-item:hover,
    .ros-ac-item.ros-ac-active {
      background: rgba(99, 102, 241, 0.28);
    }
    .ros-ac-empty {
      padding: 10px 12px;
      color: var(--descrip-text, #9ca3af);
      font-size: 11px;
      line-height: 1.4;
    }
    .ros-ac-thumb {
      width: 80px;
      height: 60px;
      border-radius: 6px;
      object-fit: cover;
      background: rgba(255, 255, 255, 0.06);
      border: 1px solid var(--border-color, #383b4a);
      flex-shrink: 0;
      display: flex;
      align-items: center;
      justify-content: center;
      font-family: monospace;
      font-size: 12px;
      color: var(--descrip-text, #a0aec0);
    }
    .ros-ac-meta {
      min-width: 0;
      flex: 1;
    }
    .ros-ac-top {
      display: flex;
      align-items: center;
      gap: 6px;
    }
    .ros-ac-code {
      font-family: monospace;
      font-weight: 700;
      color: #a5b4fc;
    }
    .ros-ac-name {
      font-weight: 600;
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }
    .ros-ac-desc {
      color: var(--descrip-text, #9ca3af);
      font-size: 11px;
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
      margin-top: 1px;
    }
  `;
  document.head.appendChild(style);
}

function setTextareaValueReactive(textarea, newValue, syncWidgetFn) {
  // Use native prototype setter so Vue 3 v-model / reactive wrappers detect the change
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

export function attachAutocomplete(textarea, getProjectId, syncWidgetFn = null) {
  if (!textarea) return null;
  if (textarea._rosAutocompleteController) {
    // Update resolvers in case node/project reference refreshed
    textarea._rosAutocompleteController.updateResolvers(getProjectId, syncWidgetFn);
    return textarea._rosAutocompleteController;
  }

  ensureStyles();

  let resolveProjectId = getProjectId;
  let syncWidget = syncWidgetFn;

  const popup = document.createElement("div");
  popup.className = "ros-ac-popup";
  popup.style.display = "none";
  popup.innerHTML = `
    <div class="ros-ac-header">
      <span class="ros-ac-mode"></span>
      <span style="opacity:.75;font-family:monospace;">↑↓ · Enter · Esc</span>
    </div>
    <div class="ros-ac-list"></div>
  `;
  document.body.appendChild(popup);

  const modeEl = popup.querySelector(".ros-ac-mode");
  const listEl = popup.querySelector(".ros-ac-list");

  let items = [];
  let activeIdx = 0;
  let triggerPos = -1;
  let isOpen = false;
  let requestSeq = 0;

  function closePopup() {
    isOpen = false;
    items = [];
    popup.style.display = "none";
  }

  function positionPopup() {
    const rect = textarea.getBoundingClientRect();
    const popupWidth = Math.min(450, window.innerWidth - 16);
    const left = Math.max(8, Math.min(rect.left, window.innerWidth - popupWidth - 8));
    const spaceBelow = window.innerHeight - rect.bottom;
    if (spaceBelow >= 260 || rect.top < 260) {
      popup.style.top = `${Math.min(window.innerHeight - 60, Math.max(8, rect.bottom + 4))}px`;
      popup.style.bottom = "auto";
    } else {
      popup.style.top = "auto";
      popup.style.bottom = `${Math.max(8, window.innerHeight - rect.top + 4)}px`;
    }
    popup.style.left = `${left}px`;
  }

  function insertItem(idx) {
    const el = items[idx];
    if (!el) return;
    const pos = typeof textarea.selectionStart === "number" ? textarea.selectionStart : textarea.value.length;
    const before = textarea.value.slice(0, triggerPos);
    const after = textarea.value.slice(pos);
    // Insert by human-readable alias (fallback to immutable code if alias empty)
    const token = `${el.prefix}${el.alias || el.code} `;
    const nextValue = before + token + after;
    const nextPos = before.length + token.length;

    closePopup();
    setTextareaValueReactive(textarea, nextValue, syncWidget);
    textarea.focus();
    try {
      textarea.setSelectionRange(nextPos, nextPos);
    } catch {
      // ignore if browser disallows selection update
    }
  }

  function renderList(projectId, prefix, query) {
    listEl.innerHTML = "";
    if (!items.length) {
      const empty = document.createElement("div");
      empty.className = "ros-ac-empty";
      empty.textContent = query
        ? `No matches for "${prefix}${query}" in ${projectId}.`
        : `No elements with "${prefix}" in ${projectId}. Create them in Story Raw Manager (UI-02).`;
      listEl.appendChild(empty);
      return;
    }

    items.forEach((el, idx) => {
      const row = document.createElement("div");
      row.className = `ros-ac-item${idx === activeIdx ? " ros-ac-active" : ""}`;

      const firstRef = el.references && el.references[0];
      if (firstRef && firstRef.path) {
        const img = document.createElement("img");
        img.className = "ros-ac-thumb";
        img.src = getAssetUrl(projectId, firstRef.path, true);
        img.alt = el.alias || el.code;
        row.appendChild(img);
      } else {
        const badge = document.createElement("div");
        badge.className = "ros-ac-thumb";
        badge.textContent = el.category;
        row.appendChild(badge);
      }

      const catColor = CATEGORY_COLORS[el.category]?.fg || "#a5b4fc";
      const meta = document.createElement("div");
      meta.className = "ros-ac-meta";
      meta.innerHTML = `
        <div class="ros-ac-top">
          <span class="ros-ac-code" style="color:${catColor};">${el.prefix}${escapeHtml(el.alias || el.code)}</span>
          <span class="ros-ac-name">${escapeHtml(el.name)}</span>
          <span style="font-family:monospace;font-size:10px;opacity:.75;color:${catColor};margin-left:auto;">${el.code}</span>
        </div>
        <div class="ros-ac-desc">${escapeHtml((el.description || "").slice(0, 88))}</div>
      `;
      row.appendChild(meta);

      row.addEventListener("mousedown", (e) => {
        e.preventDefault();
        e.stopPropagation();
        insertItem(idx);
      });
      listEl.appendChild(row);
    });
  }

  async function evaluate() {
    if (!document.body.contains(textarea)) {
      closePopup();
      popup.remove();
      return;
    }
    const pos = typeof textarea.selectionStart === "number" ? textarea.selectionStart : textarea.value.length;
    const before = textarea.value.slice(0, pos);
    // Trigger on @ or + at start of text or after whitespace / common punctuation (avoids user@mail.com)
    const match = before.match(/(?:^|[\s(\["',;])([@+])([A-Za-z0-9_-]*)$/);
    if (!match) {
      closePopup();
      return;
    }

    const prefix = match[1];
    const query = match[2].toLowerCase();
    triggerPos = pos - match[2].length - 1;
    const mySeq = ++requestSeq;

    let projectId = "";
    try {
      projectId = resolveProjectId ? resolveProjectId() : "";
      if (!projectId) {
        const prjs = await listProjects();
        projectId = prjs[0]?.folder_id || "";
      }
    } catch (err) {
      console.warn("[RawOrganizerStory] Error resolving project for autocomplete:", err);
    }

    if (!projectId) {
      closePopup();
      return;
    }

    try {
      const allElements = await listElements(projectId);
      if (mySeq !== requestSeq) return; // Stale async response

      items = allElements.filter(
        (el) =>
          el.prefix === prefix &&
          (el.code.toLowerCase().includes(query) ||
            (el.alias || "").toLowerCase().includes(query) ||
            (el.name || "").toLowerCase().includes(query))
      );

      activeIdx = items.length ? Math.min(activeIdx, items.length - 1) : 0;
      modeEl.textContent =
        prefix === "@"
          ? "Entities (@ CHR · ENV · OBJ · KFR)"
          : "Direction & Style (+ EXP · LIT · ANM · MOV · FRM · STY)";
      renderList(projectId, prefix, query);
      positionPopup();
      popup.style.display = "block";
      isOpen = true;
    } catch (err) {
      console.warn("[RawOrganizerStory] Autocomplete fetch failed:", err);
      closePopup();
    }
  }

  textarea.addEventListener("input", evaluate);
  textarea.addEventListener("click", evaluate);
  textarea.addEventListener("keyup", (e) => {
    if (["ArrowLeft", "ArrowRight", "Home", "End", "Backspace"].includes(e.key)) {
      evaluate();
    }
  });
  textarea.addEventListener("blur", () => setTimeout(closePopup, 180));

  // Capture phase so ComfyUI/LiteGraph shortcuts don't hijack Enter/Esc/Arrows while popup is open
  textarea.addEventListener(
    "keydown",
    (e) => {
      if (!isOpen) return;
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        closePopup();
        return;
      }
      if (!items.length) return;
      if (e.key === "ArrowDown") {
        e.preventDefault();
        e.stopPropagation();
        activeIdx = (activeIdx + 1) % items.length;
        renderList(resolveProjectId ? resolveProjectId() : "", items[0].prefix, "");
      } else if (e.key === "ArrowUp") {
        e.preventDefault();
        e.stopPropagation();
        activeIdx = (activeIdx - 1 + items.length) % items.length;
        renderList(resolveProjectId ? resolveProjectId() : "", items[0].prefix, "");
      } else if (e.key === "Enter" || e.key === "Tab") {
        e.preventDefault();
        e.stopPropagation();
        insertItem(activeIdx);
      }
    },
    true
  );

  const controller = {
    evaluate,
    closePopup,
    updateResolvers(nextGetProjectId, nextSyncWidget) {
      resolveProjectId = nextGetProjectId;
      syncWidget = nextSyncWidget;
    },
  };
  textarea._rosAutocompleteController = controller;
  return controller;
}

function escapeHtml(str) {
  return String(str || "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}
