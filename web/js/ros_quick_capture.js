/**
 * UI-04A & UI-04B: Right-click quick capture into Story Raw from ANY ComfyUI textbox or image.
 *   - UI-04A: Highlight text in any ComfyUI <textarea>/<input> -> Right-click -> Radial Dial -> Create element
 *   - UI-04B: Right-click any ComfyUI image node or preview <img> -> Radial Dial -> Create new or attach to existing
 */

import {
  analyzeImagePreview,
  analyzeReference,
  listElements,
  listProjects,
  saveElement,
  uploadReference,
} from "./ros_api.js";
import { openCategoryRadialPicker } from "./ros_radial_dial.js";

const STYLE_ID = "ros-quick-capture-styles";

function ensureStyles() {
  if (document.getElementById(STYLE_ID)) return;
  const style = document.createElement("style");
  style.id = STYLE_ID;
  style.textContent = `
    .ros-ctx-menu {
      position: fixed; z-index: 999998;
      min-width: 230px;
      background: var(--comfy-menu-bg, #1b1e28);
      color: var(--input-text, #eceef5);
      border: 1px solid #6366f1;
      border-radius: 10px;
      box-shadow: 0 14px 36px rgba(0, 0, 0, 0.65);
      overflow: hidden;
      font-family: system-ui, -apple-system, sans-serif;
      font-size: 12px;
      padding: 4px;
    }
    .ros-ctx-btn {
      width: 100%; text-align: left;
      padding: 7px 10px; border-radius: 6px;
      border: none; background: transparent; color: inherit;
      cursor: pointer; display: flex; align-items: center; gap: 8px;
      font-size: 12px;
    }
    .ros-ctx-btn:hover { background: rgba(99, 102, 241, 0.28); }
    .ros-ctx-primary { font-weight: 700; color: #a5b4fc; }
    .ros-ctx-sep { height: 1px; background: rgba(255,255,255,0.08); margin: 4px 2px; }

    .ros-qc-overlay {
      position: fixed; inset: 0; z-index: 999997;
      background: rgba(0, 0, 0, 0.68);
      display: flex; align-items: center; justify-content: center; padding: 16px;
      font-family: system-ui, -apple-system, sans-serif;
      color: var(--input-text, #eceef5);
    }
    .ros-qc-card {
      width: min(500px, 94vw);
      background: var(--comfy-menu-bg, #191b22);
      border: 1px solid var(--border-color, #3b3f52);
      border-radius: 13px;
      overflow: hidden;
      box-shadow: 0 24px 60px rgba(0, 0, 0, 0.7);
    }
    .ros-qc-head {
      padding: 11px 14px;
      border-bottom: 1px solid var(--border-color, #2f3344);
      display: flex; justify-content: space-between; align-items: center;
      font-size: 13px; font-weight: 700;
    }
    .ros-qc-body { padding: 14px; display: flex; flex-direction: column; gap: 10px; font-size: 12px; }
    .ros-qc-input, .ros-qc-select, .ros-qc-textarea {
      width: 100%; box-sizing: border-box;
      font-size: 12px; padding: 7px 9px; border-radius: 7px;
      border: 1px solid var(--border-color, #3b3f52);
      background: var(--comfy-input-bg, #12141a);
      color: var(--input-text, #eceef5);
    }
    .ros-qc-btn {
      font-size: 12px; padding: 6px 12px; border-radius: 7px;
      border: 1px solid var(--border-color, #3b3f52);
      background: var(--comfy-input-bg, #232633);
      color: var(--input-text, #eceef5);
      cursor: pointer; font-weight: 600;
    }
    .ros-qc-btn-primary { background: #4f46e5; border-color: #6366f1; color: #fff; }
    .ros-qc-toast {
      position: fixed; bottom: 70px; right: 18px; z-index: 999999;
      background: #4f46e5; color: #fff;
      font-family: system-ui, -apple-system, sans-serif;
      font-size: 12px; font-weight: 600;
      padding: 9px 14px; border-radius: 9px;
      box-shadow: 0 10px 28px rgba(0,0,0,0.55);
    }
  `;
  document.head.appendChild(style);
}

function showQuickToast(msg) {
  ensureStyles();
  const t = document.createElement("div");
  t.className = "ros-qc-toast";
  t.textContent = msg;
  document.body.appendChild(t);
  setTimeout(() => t.remove(), 2600);
}

function suggestAliasFromText(text, fallback = "element") {
  const words = String(text || "")
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/[^a-zA-Z0-9\s]+/g, " ")
    .trim()
    .split(/\s+/)
    .slice(0, 3)
    .join("_")
    .toLowerCase();
  return words || fallback;
}

function suggestNameFromText(text, fallback = "New element") {
  const clean = String(text || "").trim().replace(/\s+/g, " ");
  if (!clean) return fallback;
  const words = clean.split(" ").slice(0, 4).join(" ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

/**
 * UI-04A: Save selected text from any ComfyUI textbox into chosen Story Raw category.
 */
async function openQuickTextSaveDialog({ selectedText, category, defaultProjectId, onCreated }) {
  ensureStyles();
  const projects = await listProjects();
  if (!projects.length) {
    alert("There are no projects in Story Raw yet. Create one first in Story Raw Manager.");
    return;
  }
  const activePrjId = projects.some((p) => p.folder_id === defaultProjectId)
    ? defaultProjectId
    : projects[0].folder_id;

  const overlay = document.createElement("div");
  overlay.className = "ros-qc-overlay";
  overlay.innerHTML = `
    <div class="ros-qc-card">
      <div class="ros-qc-head">
        <span>✦ New element in <span style="color:${category.color};">${category.prefix}${category.id} ${category.label}</span></span>
        <button id="qc-x" class="ros-qc-btn" style="padding:2px 8px;">✕</button>
      </div>
      <div class="ros-qc-body">
        <div>
          <label style="display:block;font-size:11px;opacity:.75;margin-bottom:3px;">Target project</label>
          <select id="qc-prj" class="ros-qc-select">
            ${projects.map((p) => `<option value="${p.folder_id}" ${p.folder_id === activePrjId ? "selected" : ""}>${p.code} · ${escapeHtml(p.name)}</option>`).join("")}
          </select>
        </div>
        <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
          <div>
            <label style="display:block;font-size:11px;opacity:.75;margin-bottom:3px;">Alias (${category.prefix}alias)</label>
            <input id="qc-alias" class="ros-qc-input" style="font-family:monospace;" value="${escapeHtml(suggestAliasFromText(selectedText, category.id.toLowerCase()))}" />
          </div>
          <div>
            <label style="display:block;font-size:11px;opacity:.75;margin-bottom:3px;">Name</label>
            <input id="qc-name" class="ros-qc-input" value="${escapeHtml(suggestNameFromText(selectedText, category.label))}" />
          </div>
        </div>
        <div>
          <label style="display:block;font-size:11px;opacity:.75;margin-bottom:3px;">Captured description</label>
          <textarea id="qc-desc" class="ros-qc-textarea" rows="4">${escapeHtml(selectedText)}</textarea>
        </div>
        <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:4px;">
          <button id="qc-cancel" class="ros-qc-btn">Cancel</button>
          <button id="qc-save" class="ros-qc-btn ros-qc-btn-primary">Save to Story Raw</button>
        </div>
      </div>
    </div>
  `;
  document.body.appendChild(overlay);

  const close = () => overlay.remove();
  overlay.querySelector("#qc-x").addEventListener("click", close);
  overlay.querySelector("#qc-cancel").addEventListener("click", close);
  overlay.addEventListener("click", (e) => {
    if (e.target === overlay) close();
  });

  overlay.querySelector("#qc-save").addEventListener("click", async () => {
    const pid = overlay.querySelector("#qc-prj").value;
    const alias = overlay.querySelector("#qc-alias").value.trim();
    const name = overlay.querySelector("#qc-name").value.trim();
    const description = overlay.querySelector("#qc-desc").value.trim();
    try {
      const saved = await saveElement(pid, {
        category: category.id,
        alias,
        name: name || alias || category.label,
        description,
      });
      close();
      showQuickToast(`✓ Saved ${saved.prefix}${saved.alias} (${saved.code}) in ${pid}`);
      onCreated?.(pid, saved);
    } catch (err) {
      alert(`Error saving element: ${err.message}`);
    }
  });
}

/**
 * UI-04B: Capture any ComfyUI image via Radial Dial -> Create new element or attach to existing,
 * with automatic category-focused CLIP image analysis.
 */
export function openQuickImageCapture({
  imageUrl,
  filename = "comfy_ref.png",
  x,
  y,
  defaultProjectId = "",
  getClipHint = null,
  onCreated = null,
}) {
  ensureStyles();
  openCategoryRadialPicker({
    x: x ?? window.innerWidth / 2,
    y: y ?? window.innerHeight / 2,
    title: "Save Image",
    subtitle: "Choose category (1–9, 0)",
    onSelectCategory: async (cat) => {
      try {
        await openQuickImageDestDialog({
          imageUrl,
          filename,
          category: cat,
          defaultProjectId,
          getClipHint,
          onCreated,
        });
      } catch (err) {
        alert(`Error preparing image capture: ${err.message}`);
      }
    },
  });
}

async function openQuickImageDestDialog({
  imageUrl,
  filename,
  category,
  defaultProjectId,
  getClipHint = null,
  onCreated,
}) {
  const projects = await listProjects();
  if (!projects.length) {
    alert("There are no projects in Story Raw yet. Create one first in Story Raw Manager.");
    return;
  }
  const activePrjId = projects.some((p) => p.folder_id === defaultProjectId)
    ? defaultProjectId
    : projects[0].folder_id;

  const isKfr = category.id === "KFR";
  const overlay = document.createElement("div");
  overlay.className = "ros-qc-overlay";
  overlay.innerHTML = `
    <div class="ros-qc-card" style="width:min(540px,95vw);">
      <div class="ros-qc-head">
        <span>🖼 Image → <span style="color:${category.color};">${category.prefix}${category.id} ${category.label}</span></span>
        <button id="qci-x" class="ros-qc-btn" style="padding:2px 8px;">✕</button>
      </div>
      <div class="ros-qc-body">
        <div style="display:flex;gap:12px;align-items:center;">
          <img src="${escapeHtml(imageUrl)}" style="width:110px;height:86px;object-fit:cover;border-radius:8px;border:1px solid #3b3f52;background:#0f1117;" />
          <div style="flex:1;display:flex;flex-direction:column;gap:6px;">
            <label style="font-size:11px;opacity:.75;">Target project</label>
            <select id="qci-prj" class="ros-qc-select">
              ${projects.map((p) => `<option value="${p.folder_id}" ${p.folder_id === activePrjId ? "selected" : ""}>${p.code} · ${escapeHtml(p.name)}</option>`).join("")}
            </select>
            <select id="qci-mode" class="ros-qc-select">
              <option value="new">+ Create new element in ${category.label}</option>
              <option value="existing">📎 Attach to existing element</option>
            </select>
          </div>
        </div>

        <div id="qci-new-wrap" style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
          <div>
            <label style="display:block;font-size:11px;opacity:.75;margin-bottom:3px;">Alias (${category.prefix}alias)</label>
            <input id="qci-alias" class="ros-qc-input" style="font-family:monospace;" value="${escapeHtml(suggestAliasFromText(filename.replace(/\.[^.]+$/, ""), category.id.toLowerCase()))}" />
          </div>
          <div>
            <label style="display:block;font-size:11px;opacity:.75;margin-bottom:3px;">Name (helps focus analysis)</label>
            <input id="qci-name" class="ros-qc-input" value="" placeholder="e.g., Aria, Neon Rim Light, Watch..." />
          </div>
        </div>

        <div id="qci-existing-wrap" style="display:none;">
          <label style="display:block;font-size:11px;opacity:.75;margin-bottom:3px;">Existing element</label>
          <select id="qci-el-sel" class="ros-qc-select"></select>
        </div>

        ${
          isKfr
            ? `<div>
                <label style="display:block;font-size:11px;opacity:.75;margin-bottom:3px;">Story Frame slot</label>
                <select id="qci-kfr-role" class="ros-qc-select">
                  <option value="firstframe">▶ firstframe (Opening frame)</option>
                  <option value="lastframe">⏹ lastframe (Closing frame)</option>
                </select>
              </div>`
            : ""
        }

        <div>
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:4px;">
            <label style="font-size:11px;opacity:.75;">Extracted description for <strong>${category.label}</strong></label>
            <button id="qci-analyze-now" type="button" class="ros-qc-btn" style="padding:3px 9px;font-size:11px;border-color:#10b981;color:#6ee7b7;background:rgba(16,185,129,0.14);">🔍 Analyze now</button>
          </div>
          <textarea id="qci-desc" class="ros-qc-textarea" rows="3" placeholder="Leave blank for CLIP to generate the description automatically on save, or click 🔍 Analyze now to preview..."></textarea>
        </div>

        <label style="display:flex;align-items:center;gap:7px;font-size:12px;cursor:pointer;">
          <input id="qci-auto-analyze" type="checkbox" checked />
          <span>Automatically analyze image with CLIP for <strong>${category.label}</strong> on save</span>
        </label>

        <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:4px;">
          <button id="qci-cancel" class="ros-qc-btn">Cancel</button>
          <button id="qci-save" class="ros-qc-btn ros-qc-btn-primary">Save Image</button>
        </div>
      </div>
    </div>
  `;
  document.body.appendChild(overlay);

  const prjSel = overlay.querySelector("#qci-prj");
  const modeSel = overlay.querySelector("#qci-mode");
  const elSel = overlay.querySelector("#qci-el-sel");
  const descEl = overlay.querySelector("#qci-desc");
  const autoCheck = overlay.querySelector("#qci-auto-analyze");
  const analyzeNowBtn = overlay.querySelector("#qci-analyze-now");

  let existingElementsCache = [];
  let analyzedManually = false;

  async function fetchImageAsFile() {
    const resp = await fetch(imageUrl);
    if (!resp.ok) throw new Error(`Could not download image (${resp.status})`);
    const blob = await resp.blob();
    return new File([blob], filename || "comfy_ref.png", { type: blob.type || "image/png" });
  }

  async function populateExisting() {
    existingElementsCache = (await listElements(prjSel.value, { forceRefresh: true })).filter(
      (e) => e.category === category.id
    );
    if (!existingElementsCache.length) {
      elSel.innerHTML = `<option value="">(No elements in ${category.label})</option>`;
    } else {
      elSel.innerHTML = existingElementsCache
        .map((e) => `<option value="${e.code}">${e.prefix}${escapeHtml(e.alias || e.code)} — ${escapeHtml(e.name)} (${e.code})</option>`)
        .join("");
    }
  }

  modeSel.addEventListener("change", () => {
    const isNew = modeSel.value === "new";
    overlay.querySelector("#qci-new-wrap").style.display = isNew ? "grid" : "none";
    overlay.querySelector("#qci-existing-wrap").style.display = isNew ? "none" : "block";
    if (!isNew) populateExisting();
  });
  prjSel.addEventListener("change", () => {
    if (modeSel.value === "existing") populateExisting();
  });

  // Preview analysis directly inside the quick capture dialog before saving
  analyzeNowBtn.addEventListener("click", async () => {
    const orig = analyzeNowBtn.textContent;
    analyzeNowBtn.disabled = true;
    analyzeNowBtn.textContent = "Analyzing...";
    try {
      const file = await fetchImageAsFile();
      const clipHint = typeof getClipHint === "function" ? getClipHint() : null;
      const kfrRole = isKfr ? overlay.querySelector("#qci-kfr-role").value : "general";

      let targetName = overlay.querySelector("#qci-name").value.trim();
      let baseDesc = descEl.value.trim();
      if (modeSel.value === "existing") {
        const chosen = existingElementsCache.find((e) => e.code === elSel.value);
        if (chosen) {
          targetName = chosen.name || "";
          if (!baseDesc) baseDesc = chosen.description || "";
        }
      }

      const res = await analyzeImagePreview(file, {
        category: category.id,
        role: kfrRole,
        elementName: targetName,
        existingDescription: baseDesc,
        clipHint,
      });
      if (res.description) {
        descEl.value = baseDesc ? `${baseDesc}\n\n${res.description}` : res.description;
        analyzedManually = true;
      }
    } catch (err) {
      alert(`Could not analyze image:\n${err.message}`);
    } finally {
      analyzeNowBtn.disabled = false;
      analyzeNowBtn.textContent = orig;
    }
  });

  const close = () => overlay.remove();
  overlay.querySelector("#qci-x").addEventListener("click", close);
  overlay.querySelector("#qci-cancel").addEventListener("click", close);
  overlay.addEventListener("click", (e) => {
    if (e.target === overlay) close();
  });

  overlay.querySelector("#qci-save").addEventListener("click", async () => {
    const saveBtn = overlay.querySelector("#qci-save");
    saveBtn.disabled = true;
    saveBtn.textContent = "Saving...";
    try {
      const pid = prjSel.value;
      const file = await fetchImageAsFile();

      let targetCode = "";
      if (modeSel.value === "new") {
        const alias = overlay.querySelector("#qci-alias").value.trim();
        const name = overlay.querySelector("#qci-name").value.trim();
        const created = await saveElement(pid, {
          category: category.id,
          alias,
          name: name || alias || `New ${category.label}`,
          description: descEl.value.trim(),
        });
        targetCode = created.code;
      } else {
        targetCode = elSel.value;
        if (!targetCode) throw new Error("No existing element selected.");
        if (analyzedManually && descEl.value.trim()) {
          const chosen = existingElementsCache.find((e) => e.code === targetCode);
          if (chosen) {
            await saveElement(pid, {
              ...chosen,
              description: descEl.value.trim(),
            });
          }
        }
      }

      const kfrRole = isKfr ? overlay.querySelector("#qci-kfr-role").value : "";
      let updated = await uploadReference(pid, targetCode, file, {
        role: kfrRole,
        caption: isKfr ? kfrRole : filename,
        replaceRole: isKfr,
      });

      // Run automatic category-focused analysis if checked and not already previewed manually
      let analysisNote = "";
      if (autoCheck.checked && !analyzedManually) {
        saveBtn.textContent = "Analyzing with CLIP...";
        try {
          const clipHint = typeof getClipHint === "function" ? getClipHint() : null;
          const newestRef = updated.references?.[updated.references.length - 1];
          const refIdToAnalyze = kfrRole === "firstframe" ? updated.references?.[0]?.id || "" : newestRef?.id || "";
          const res = await analyzeReference(pid, targetCode, {
            refId: refIdToAnalyze,
            existingDescription: updated.description || "",
            clipHint,
            saveToElement: true,
          });
          if (res.element) updated = res.element;
          analysisNote = " + description generated";
        } catch (analyzeErr) {
          analysisNote = ` (not analyzed: ${analyzeErr.message})`;
        }
      }

      close();
      showQuickToast(`✓ Image saved to ${updated.prefix}${updated.alias} (${updated.code})${analysisNote}`);
      onCreated?.(pid, updated);
    } catch (err) {
      alert(`Error saving image: ${err.message}`);
      saveBtn.disabled = false;
      saveBtn.textContent = "Save Image";
    }
  });
}

let _quickCaptureInstalled = false;

/**
 * Install global right-click capture for selected text (UI-04A) and preview images (UI-04B).
 */
export function installGlobalQuickCapture({ getDefaultProjectId, getClipHint = null, onCreated }) {
  if (_quickCaptureInstalled) return;
  _quickCaptureInstalled = true;
  ensureStyles();

  let openCtxMenu = null;
  const closeCtxMenu = () => {
    if (openCtxMenu) {
      openCtxMenu.remove();
      openCtxMenu = null;
    }
  };

  document.addEventListener("mousedown", (e) => {
    if (openCtxMenu && !openCtxMenu.contains(e.target)) {
      closeCtxMenu();
    }
  });

  document.addEventListener(
    "contextmenu",
    (e) => {
      const target = e.target;
      if (!target) return;
      if (target.closest?.("#ros-manager-overlay, #ros-profile-manager-overlay, .ros-qc-overlay")) return;

      // UI-04A: Selected text inside ANY <textarea> or <input type="text"> in ComfyUI
      if (
        (target.tagName === "TEXTAREA" || (target.tagName === "INPUT" && target.type === "text")) &&
        typeof target.selectionStart === "number" &&
        target.selectionStart !== target.selectionEnd
      ) {
        const selectedText = target.value.slice(target.selectionStart, target.selectionEnd).trim();
        if (!selectedText) return;

        e.preventDefault();
        e.stopPropagation();
        closeCtxMenu();

        const menu = document.createElement("div");
        menu.className = "ros-ctx-menu";
        const mx = Math.min(window.innerWidth - 250, e.clientX);
        const my = Math.min(window.innerHeight - 130, e.clientY);
        menu.style.left = `${Math.max(8, mx)}px`;
        menu.style.top = `${Math.max(8, my)}px`;
        menu.innerHTML = `
          <button class="ros-ctx-btn ros-ctx-primary" id="ros-ctx-add-text">✦ Add selection to Story Raw...</button>
          <div class="ros-ctx-sep"></div>
          <button class="ros-ctx-btn" id="ros-ctx-copy">Copy text</button>
          <button class="ros-ctx-btn" id="ros-ctx-cut">Cut text</button>
        `;
        document.body.appendChild(menu);
        openCtxMenu = menu;

        menu.querySelector("#ros-ctx-add-text").addEventListener("click", () => {
          const cx = e.clientX;
          const cy = e.clientY;
          closeCtxMenu();
          openCategoryRadialPicker({
            x: cx,
            y: cy,
            title: "Save Text",
            subtitle: "Choose category (1–9, 0)",
            onSelectCategory: (cat) => {
              openQuickTextSaveDialog({
                selectedText,
                category: cat,
                defaultProjectId: getDefaultProjectId?.() || "",
                onCreated,
              });
            },
          });
        });

        menu.querySelector("#ros-ctx-copy").addEventListener("click", () => {
          navigator.clipboard?.writeText(selectedText).catch(() => {});
          closeCtxMenu();
        });

        menu.querySelector("#ros-ctx-cut").addEventListener("click", () => {
          navigator.clipboard?.writeText(selectedText).catch(() => {});
          const s = target.selectionStart;
          const end = target.selectionEnd;
          target.value = target.value.slice(0, s) + target.value.slice(end);
          target.dispatchEvent(new Event("input", { bubbles: true }));
          closeCtxMenu();
        });
        return;
      }

      // UI-04B (DOM <img>): Right-click directly on a ComfyUI preview/gallery <img>
      if (target.tagName === "IMG" && target.src && target.src.includes("/view")) {
        e.preventDefault();
        e.stopPropagation();
        closeCtxMenu();

        const menu = document.createElement("div");
        menu.className = "ros-ctx-menu";
        menu.style.left = `${Math.max(8, Math.min(window.innerWidth - 250, e.clientX))}px`;
        menu.style.top = `${Math.max(8, Math.min(window.innerHeight - 80, e.clientY))}px`;
        menu.innerHTML = `
          <button class="ros-ctx-btn ros-ctx-primary" id="ros-ctx-add-img">🖼 Add image to Story Raw...</button>
        `;
        document.body.appendChild(menu);
        openCtxMenu = menu;

        menu.querySelector("#ros-ctx-add-img").addEventListener("click", () => {
          const cx = e.clientX;
          const cy = e.clientY;
          const url = target.src;
          const params = new URL(url, window.location.origin).searchParams;
          const fname = params.get("filename") || "comfy_image.png";
          closeCtxMenu();
          openQuickImageCapture({
            imageUrl: url,
            filename: fname,
            x: cx,
            y: cy,
            defaultProjectId: getDefaultProjectId?.() || "",
            getClipHint,
            onCreated,
          });
        });
      }
    },
    true
  );
}

function escapeHtml(str) {
  return String(str || "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}
