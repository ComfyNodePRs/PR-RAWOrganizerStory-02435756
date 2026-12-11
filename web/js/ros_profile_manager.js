/**
 * UI-06: Profile & System Prompt JSON Manager modal for NOD-02 (ROS_LLMEnhancer).
 * Allows creating, editing, duplicating, saving, importing, exporting, and deleting
 * dual-treatment model profile JSON files (`profiles/*.json`) directly inside ComfyUI.
 */

import {
  deleteProfile,
  getExportProfileUrl,
  importProfileFile,
  importProfileJsonPayload,
  listProfiles,
  saveProfile,
} from "./ros_api.js";

const STYLE_ID = "ros-profile-manager-styles";

function ensureStyles() {
  if (document.getElementById(STYLE_ID)) return;
  const style = document.createElement("style");
  style.id = STYLE_ID;
  style.textContent = `
    .ros-pm-overlay {
      position: fixed; inset: 0; z-index: 10045;
      background: rgba(0, 0, 0, 0.7);
      display: flex; align-items: center; justify-content: center;
      padding: 16px;
      font-family: system-ui, -apple-system, sans-serif;
      color: var(--input-text, #eceef5);
    }
    .ros-pm-modal {
      width: min(1100px, 96vw);
      height: min(840px, 92vh);
      background: var(--comfy-menu-bg, #191b22);
      border: 1px solid var(--border-color, #3b3f52);
      border-radius: 14px;
      display: flex; flex-direction: column;
      overflow: hidden;
      box-shadow: 0 24px 64px rgba(0, 0, 0, 0.65);
    }
    .ros-pm-header {
      padding: 12px 16px;
      border-bottom: 1px solid var(--border-color, #2f3344);
      display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px;
      background: rgba(255, 255, 255, 0.02);
    }
    .ros-pm-row { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
    .ros-pm-body {
      flex: 1; min-height: 0;
      display: grid; grid-template-columns: 270px 1fr;
    }
    @media (max-width: 760px) {
      .ros-pm-body { grid-template-columns: 1fr; }
    }
    .ros-pm-sidebar {
      border-right: 1px solid var(--border-color, #2f3344);
      background: rgba(0, 0, 0, 0.16);
      overflow-y: auto;
    }
    .ros-pm-item {
      padding: 10px 12px;
      border-bottom: 1px solid rgba(255, 255, 255, 0.05);
      cursor: pointer;
    }
    .ros-pm-item:hover { background: rgba(255, 255, 255, 0.04); }
    .ros-pm-item.active {
      background: rgba(99, 102, 241, 0.22);
      border-left: 3px solid #818cf8;
      padding-left: 9px;
    }
    .ros-pm-detail {
      min-height: 0; overflow-y: auto; padding: 14px 16px;
      display: flex; flex-direction: column; gap: 12px;
    }
    .ros-pm-card {
      background: rgba(0, 0, 0, 0.18);
      border: 1px solid var(--border-color, #2f3344);
      border-radius: 10px; padding: 12px;
      display: flex; flex-direction: column; gap: 10px;
    }
    .ros-pm-grid-2 { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
    .ros-pm-grid-3 { display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 10px; }
    .ros-pm-label { display: block; font-size: 11px; color: var(--descrip-text, #9ca3af); margin-bottom: 4px; }
    .ros-pm-input, .ros-pm-select, .ros-pm-textarea {
      width: 100%; box-sizing: border-box;
      font-size: 12px; padding: 6px 9px; border-radius: 7px;
      border: 1px solid var(--border-color, #3b3f52);
      background: var(--comfy-input-bg, #12141a);
      color: var(--input-text, #eceef5);
    }
    .ros-pm-textarea { resize: vertical; font-family: monospace; line-height: 1.45; }
    .ros-pm-btn {
      font-size: 12px; padding: 5px 10px; border-radius: 7px;
      border: 1px solid var(--border-color, #3b3f52);
      background: var(--comfy-input-bg, #232633);
      color: var(--input-text, #eceef5);
      cursor: pointer; font-weight: 500;
    }
    .ros-pm-btn:hover:not(:disabled) { border-color: #818cf8; }
    .ros-pm-btn-primary { background: #4f46e5; border-color: #6366f1; color: #fff; font-weight: 600; }
    .ros-pm-btn-danger { border-color: #ef4444; color: #f87171; background: rgba(239, 68, 68, 0.08); }
    .ros-pm-status {
      padding: 7px 16px; font-size: 12px;
      border-top: 1px solid var(--border-color, #2f3344);
      color: var(--descrip-text, #9ca3af);
      display: flex; justify-content: space-between;
    }
  `;
  document.head.appendChild(style);
}

export async function openProfileManager({ initialProfileId = null, onProfilesChanged = null } = {}) {
  ensureStyles();

  const prev = document.getElementById("ros-profile-manager-overlay");
  if (prev) prev.remove();

  const overlay = document.createElement("div");
  overlay.id = "ros-profile-manager-overlay";
  overlay.className = "ros-pm-overlay";

  const state = {
    profiles: [],
    selectedId: initialProfileId,
    viewMode: "visual",
  };

  overlay.innerHTML = `
    <div class="ros-pm-modal">
      <div class="ros-pm-header">
        <div class="ros-pm-row">
          <strong style="font-size:15px;">Profiles & System Prompts Manager (JSON)</strong>
          <span style="font-family:monospace;font-size:11px;padding:2px 7px;border-radius:6px;background:rgba(99,102,241,0.22);color:#a5b4fc;border:1px solid rgba(99,102,241,0.4);">UI-06 · NOD-02</span>
        </div>
        <div class="ros-pm-row">
          <button id="pm-btn-new" class="ros-pm-btn ros-pm-btn-primary">+ New Profile</button>
          <button id="pm-btn-dup" class="ros-pm-btn">⧉ Duplicate</button>
          <button id="pm-btn-import" class="ros-pm-btn">↓ Import .json</button>
          <button id="pm-btn-close" class="ros-pm-btn">✕ Close</button>
        </div>
      </div>

      <div class="ros-pm-body">
        <div id="pm-sidebar" class="ros-pm-sidebar"></div>
        <div id="pm-detail" class="ros-pm-detail"></div>
      </div>

      <div class="ros-pm-status">
        <span id="pm-status-msg">Ready — each profile is saved as profiles/&lt;id&gt;.json</span>
        <span style="font-family:monospace;">text_treatment + image_treatment</span>
      </div>
    </div>
  `;

  document.body.appendChild(overlay);
  const $ = (s) => overlay.querySelector(s);
  const setStatus = (m) => ($("#pm-status-msg").textContent = m);

  async function reloadProfiles(selectId = null, notify = false) {
    state.profiles = await listProfiles({ forceRefresh: true });
    if (selectId && state.profiles.some((p) => p.profile_id === selectId)) {
      state.selectedId = selectId;
    } else if (!state.profiles.some((p) => p.profile_id === state.selectedId)) {
      state.selectedId = state.profiles[0]?.profile_id || null;
    }
    renderSidebar();
    renderDetail();
    if (notify && onProfilesChanged) {
      onProfilesChanged(state.profiles, state.selectedId);
    }
  }

  function renderSidebar() {
    const sb = $("#pm-sidebar");
    sb.innerHTML = state.profiles
      .map((p) => {
        const active = p.profile_id === state.selectedId ? " active" : "";
        return `
          <div class="ros-pm-item${active}" data-pid="${p.profile_id}">
            <div style="font-family:monospace;font-size:12px;font-weight:700;color:#a5b4fc;">${escapeHtml(p.profile_id)}.json</div>
            <div style="font-size:12px;font-weight:600;margin-top:2px;">${escapeHtml(p.display_name)}</div>
            <div style="font-size:11px;opacity:.68;margin-top:2px;">
              ${escapeHtml(p.text_treatment?.format || "natural_language")} · max ${p.image_treatment?.max_slots || 9} slots
            </div>
          </div>
        `;
      })
      .join("");

    sb.querySelectorAll(".ros-pm-item").forEach((el) => {
      el.addEventListener("click", () => {
        state.selectedId = el.dataset.pid;
        renderSidebar();
        renderDetail();
      });
    });
  }

  function renderDetail() {
    const detail = $("#pm-detail");
    const prof = state.profiles.find((p) => p.profile_id === state.selectedId);
    if (!prof) {
      detail.innerHTML = `<div style="padding:32px;text-align:center;opacity:.7;">Select or create a JSON profile.</div>`;
      return;
    }

    const tt = prof.text_treatment || {};
    const it = prof.image_treatment || {};
    const isVisual = state.viewMode === "visual";

    detail.innerHTML = `
      <div class="ros-pm-row" style="justify-content:space-between;border-bottom:1px solid var(--border-color,#2f3344);padding-bottom:10px;">
        <div class="ros-pm-row">
          <strong style="font-size:14px;">${escapeHtml(prof.display_name)}</strong>
          <span style="font-family:monospace;font-size:11px;opacity:.7;">profiles/${escapeHtml(prof.profile_id)}.json</span>
        </div>
        <div class="ros-pm-row">
          <button id="pm-tab-visual" class="ros-pm-btn ${isVisual ? "ros-pm-btn-primary" : ""}">Visual Editor</button>
          <button id="pm-tab-json" class="ros-pm-btn ${!isVisual ? "ros-pm-btn-primary" : ""}">Raw JSON</button>
          <a class="ros-pm-btn" style="text-decoration:none;" download="${prof.profile_id}.json" href="${getExportProfileUrl(prof.profile_id)}">↑ Export .json</a>
        </div>
      </div>
      <div id="pm-body-inner"></div>
    `;

    $("#pm-tab-visual").addEventListener("click", () => {
      state.viewMode = "visual";
      renderDetail();
    });
    $("#pm-tab-json").addEventListener("click", () => {
      state.viewMode = "json";
      renderDetail();
    });

    const inner = $("#pm-body-inner");
    if (!isVisual) {
      inner.innerHTML = `
        <div style="display:flex;flex-direction:column;gap:10px;">
          <textarea id="pm-raw-json" class="ros-pm-textarea" rows="24">${escapeHtml(JSON.stringify(prof, null, 2))}</textarea>
          <div class="ros-pm-row" style="justify-content:space-between;">
            <button id="pm-btn-del" class="ros-pm-btn ros-pm-btn-danger">🗑 Delete profile</button>
            <button id="pm-btn-save-raw" class="ros-pm-btn ros-pm-btn-primary">Save JSON</button>
          </div>
        </div>
      `;
      $("#pm-btn-save-raw").addEventListener("click", async () => {
        try {
          const parsed = JSON.parse($("#pm-raw-json").value);
          const saved = await saveProfile(parsed);
          setStatus(`✓ Profile saved: ${saved.profile_id}.json`);
          await reloadProfiles(saved.profile_id, true);
        } catch (err) {
          alert(`Invalid JSON: ${err.message}`);
        }
      });
      $("#pm-btn-del").addEventListener("click", () => handleDelete(prof));
      return;
    }

    inner.innerHTML = `
      <div style="display:flex;flex-direction:column;gap:12px;">
        <div class="ros-pm-card">
          <strong style="font-size:12px;">Profile Identity</strong>
          <div class="ros-pm-grid-2">
            <div>
              <label class="ros-pm-label">File ID (profile_id)</label>
              <input id="p-id" class="ros-pm-input" style="font-family:monospace;" value="${escapeHtml(prof.profile_id)}" />
            </div>
            <div>
              <label class="ros-pm-label">Display Name (display_name)</label>
              <input id="p-name" class="ros-pm-input" value="${escapeHtml(prof.display_name)}" />
            </div>
          </div>
          <div>
            <label class="ros-pm-label">Description</label>
            <input id="p-desc" class="ros-pm-input" value="${escapeHtml(prof.description || "")}" />
          </div>
        </div>

        <div class="ros-pm-card">
          <strong style="font-size:12px;">Text Treatment (text_treatment)</strong>
          <div>
            <label class="ros-pm-label">Model System Prompt (auto-loaded in NOD-02 when selecting this profile)</label>
            <textarea id="p-sys" class="ros-pm-textarea" rows="8">${escapeHtml(tt.system_prompt || "")}</textarea>
          </div>
          <div class="ros-pm-grid-3">
            <div>
              <label class="ros-pm-label">Format</label>
              <select id="p-fmt" class="ros-pm-select">
                ${["structured_blocks", "natural_language", "tag_based"]
                  .map((f) => `<option value="${f}" ${tt.format === f ? "selected" : ""}>${f}</option>`)
                  .join("")}
              </select>
            </div>
            <div>
              <label class="ros-pm-label">Output language</label>
              <input id="p-lang" class="ros-pm-input" value="${escapeHtml(tt.output_language || "en")}" />
            </div>
            <div>
              <label class="ros-pm-label">Reference tag (e.g., &lt;Picture {index}&gt;)</label>
              <input id="p-reftag" class="ros-pm-input" style="font-family:monospace;" value="${escapeHtml(tt.reference_tag_template || "")}" />
            </div>
          </div>
          <div class="ros-pm-grid-2">
            <div>
              <label class="ros-pm-label">Hierarchy & Conflict Resolution (conflict_resolution)</label>
              <select id="p-conflict" class="ros-pm-select">
                <option value="rank_override" ${(tt.conflict_resolution || "rank_override") === "rank_override" ? "selected" : ""}>rank_override (domain authority + order/:weight, prune conflicts)</option>
                <option value="none" ${tt.conflict_resolution === "none" ? "selected" : ""}>none (no automatic hierarchy rules)</option>
              </select>
            </div>
            <div>
              <label class="ros-pm-label">Required sections (comma-separated)</label>
              <input id="p-sections" class="ros-pm-input" style="font-family:monospace;" value="${escapeHtml((tt.required_sections || []).join(", "))}" />
            </div>
          </div>
          <div class="ros-pm-row" style="gap:16px;">
            <label style="font-size:12px;display:flex;align-items:center;gap:6px;cursor:pointer;">
              <input id="p-neg" type="checkbox" ${tt.supports_negative ? "checked" : ""} /> Supports negative prompt
            </label>
            <label style="font-size:12px;display:flex;align-items:center;gap:6px;cursor:pointer;">
              <input id="p-aud" type="checkbox" ${tt.supports_audio ? "checked" : ""} /> Supports audio / soundscape
            </label>
          </div>
        </div>

        <div class="ros-pm-card">
          <strong style="font-size:12px;">Image Treatment (image_treatment)</strong>
          <div class="ros-pm-grid-3">
            <div>
              <label class="ros-pm-label">Max slots (1-9)</label>
              <input id="p-slots" type="number" min="1" max="9" class="ros-pm-input" value="${it.max_slots ?? 9}" />
            </div>
            <div>
              <label class="ros-pm-label">Resize strategy</label>
              <select id="p-resize" class="ros-pm-select">
                ${["native", "match_max_edge", "pad_uniform", "crop_uniform"]
                  .map((r) => `<option value="${r}" ${it.slot_resize_strategy === r ? "selected" : ""}>${r}</option>`)
                  .join("")}
              </select>
            </div>
            <div>
              <label class="ros-pm-label">Max edge / Multiple of</label>
              <div class="ros-pm-grid-2">
                <input id="p-edge" type="number" min="0" class="ros-pm-input" value="${it.slot_max_edge ?? 1344}" title="slot_max_edge" />
                <input id="p-mult" type="number" min="1" class="ros-pm-input" value="${it.slot_multiple_of ?? 32}" title="slot_multiple_of" />
              </div>
            </div>
          </div>
          <div class="ros-pm-grid-2">
            <div>
              <label class="ros-pm-label">Reference slot order (slot_order_mode)</label>
              <select id="p-order" class="ros-pm-select">
                <option value="prompt_order" ${(it.slot_order_mode || "prompt_order") === "prompt_order" ? "selected" : ""}>prompt_order (match prompt order)</option>
                <option value="category_priority" ${it.slot_order_mode === "category_priority" ? "selected" : ""}>category_priority (use priority_order)</option>
              </select>
            </div>
            <div>
              <label class="ros-pm-label">Category priority order (when category_priority)</label>
              <input id="p-prio" class="ros-pm-input" style="font-family:monospace;" value="${escapeHtml((it.priority_order || []).join(", "))}" />
            </div>
          </div>
          <div>
            <label class="ros-pm-label">Image-to-text binding template (binding_instructions)</label>
            <input id="p-bind" class="ros-pm-input" style="font-family:monospace;" value="${escapeHtml(it.binding_instructions || "")}" />
          </div>
        </div>

        <div class="ros-pm-row" style="justify-content:space-between;">
          <button id="pm-btn-del" class="ros-pm-btn ros-pm-btn-danger">🗑 Delete profile</button>
          <button id="pm-btn-save" class="ros-pm-btn ros-pm-btn-primary">Save JSON Profile</button>
        </div>
      </div>
    `;

    $("#pm-btn-save").addEventListener("click", async () => {
      try {
        const payload = {
          schema_version: "1.0",
          profile_id: $("#p-id").value.trim(),
          display_name: $("#p-name").value.trim(),
          description: $("#p-desc").value.trim(),
          text_treatment: {
            output_language: $("#p-lang").value.trim() || "en",
            format: $("#p-fmt").value,
            supports_negative: $("#p-neg").checked,
            supports_audio: $("#p-aud").checked,
            conflict_resolution: $("#p-conflict").value,
            reference_tag_template: $("#p-reftag").value.trim(),
            required_sections: $("#p-sections")
              .value.split(",")
              .map((s) => s.trim())
              .filter(Boolean),
            system_prompt: $("#p-sys").value.trim(),
          },
          image_treatment: {
            ...it,
            max_slots: Math.max(1, Math.min(9, parseInt($("#p-slots").value, 10) || 9)),
            slot_order_mode: $("#p-order").value,
            slot_resize_strategy: $("#p-resize").value,
            slot_max_edge: Math.max(0, parseInt($("#p-edge").value, 10) || 0),
            slot_multiple_of: Math.max(1, parseInt($("#p-mult").value, 10) || 1),
            priority_order: $("#p-prio")
              .value.split(",")
              .map((s) => s.trim().toUpperCase())
              .filter(Boolean),
            binding_instructions: $("#p-bind").value.trim(),
          },
        };
        const saved = await saveProfile(payload);
        setStatus(`✓ Saved profiles/${saved.profile_id}.json`);
        await reloadProfiles(saved.profile_id, true);
      } catch (err) {
        alert(`Error saving profile: ${err.message}`);
      }
    });

    $("#pm-btn-del").addEventListener("click", () => handleDelete(prof));
  }

  async function handleDelete(prof) {
    if (!confirm(`Delete profile "${prof.display_name}" (${prof.profile_id}.json)?`)) return;
    try {
      await deleteProfile(prof.profile_id);
      setStatus(`Profile deleted: ${prof.profile_id}`);
      await reloadProfiles(null, true);
    } catch (err) {
      alert(`Could not delete: ${err.message}`);
    }
  }

  $("#pm-btn-new").addEventListener("click", async () => {
    const id = prompt("New profile ID (e.g., kling_2_1, ltx_video, midjourney_v7):");
    if (!id || !id.trim()) return;
    const name = prompt("Display name:", id.trim()) || id.trim();
    try {
      const saved = await saveProfile({
        profile_id: id.trim(),
        display_name: name.trim(),
        description: "Custom profile",
        text_treatment: {
          output_language: "en",
          format: "natural_language",
          supports_negative: false,
          supports_audio: false,
          conflict_resolution: "rank_override",
          reference_tag_template: "",
          required_sections: [],
          system_prompt:
            'You are a prompt director adapting a Story Bible into an optimized visual prompt. Return JSON with keys "positive" and "negative".',
        },
        image_treatment: {
          max_slots: 9,
          slot_order_mode: "prompt_order",
          priority_order: ["CHR", "ENV", "OBJ", "KFR", "STY", "LIT", "EXP", "FRM", "ANM", "MOV"],
          slot_resize_strategy: "match_max_edge",
          slot_max_edge: 1344,
          slot_multiple_of: 32,
          batch_strategy: "pad_uniform",
          batch_width: 1024,
          batch_height: 1024,
          empty_slot_policy: "none",
          binding_instructions: "Reference {index} for {name} ({category}, {role}): {caption}",
        },
      });
      setStatus(`✓ Created profiles/${saved.profile_id}.json`);
      await reloadProfiles(saved.profile_id, true);
    } catch (err) {
      alert(`Error creating profile: ${err.message}`);
    }
  });

  $("#pm-btn-dup").addEventListener("click", async () => {
    const cur = state.profiles.find((p) => p.profile_id === state.selectedId);
    if (!cur) return;
    const newId = prompt("ID for duplicated profile:", `${cur.profile_id}_custom`);
    if (!newId || !newId.trim()) return;
    try {
      const saved = await saveProfile({
        ...cur,
        profile_id: newId.trim(),
        display_name: `${cur.display_name} (Custom)`,
      });
      setStatus(`✓ Profile duplicated: ${saved.profile_id}.json`);
      await reloadProfiles(saved.profile_id, true);
    } catch (err) {
      alert(`Error duplicating profile: ${err.message}`);
    }
  });

  $("#pm-btn-import").addEventListener("click", () => {
    const imp = document.createElement("div");
    imp.className = "ros-pm-overlay";
    imp.style.zIndex = "10065";
    imp.innerHTML = `
      <div class="ros-pm-modal" style="width:min(480px,92vw);height:auto;">
        <div class="ros-pm-header">
          <strong>Import JSON Profile</strong>
          <button id="pmi-x" class="ros-pm-btn">✕</button>
        </div>
        <div style="padding:14px;display:flex;flex-direction:column;gap:10px;">
          <div>
            <label class="ros-pm-label">.json File</label>
            <input id="pmi-file" type="file" accept=".json" class="ros-pm-input" />
          </div>
          <div>
            <label class="ros-pm-label">Or paste JSON here</label>
            <textarea id="pmi-text" class="ros-pm-textarea" rows="6" placeholder='{"profile_id":"my_model","text_treatment":{...},"image_treatment":{...}}'></textarea>
          </div>
          <div>
            <label class="ros-pm-label">If ID already exists</label>
            <select id="pmi-policy" class="ros-pm-select">
              <option value="rename">Rename automatically</option>
              <option value="overwrite">Overwrite</option>
            </select>
          </div>
          <div class="ros-pm-row" style="justify-content:flex-end;">
            <button id="pmi-cancel" class="ros-pm-btn">Cancel</button>
            <button id="pmi-go" class="ros-pm-btn ros-pm-btn-primary">Import</button>
          </div>
        </div>
      </div>
    `;
    document.body.appendChild(imp);
    imp.querySelector("#pmi-x").addEventListener("click", () => imp.remove());
    imp.querySelector("#pmi-cancel").addEventListener("click", () => imp.remove());
    imp.querySelector("#pmi-go").addEventListener("click", async () => {
      const policy = imp.querySelector("#pmi-policy").value;
      const file = imp.querySelector("#pmi-file").files?.[0];
      const text = imp.querySelector("#pmi-text").value.trim();
      try {
        let rep;
        if (file) {
          rep = await importProfileFile(file, policy);
        } else if (text) {
          rep = await importProfileJsonPayload(JSON.parse(text), policy);
        } else {
          throw new Error("Select a .json file or paste JSON content.");
        }
        setStatus(`✓ Imported: ${rep.imported_ids.join(", ")}`);
        await reloadProfiles(rep.imported_ids[0], true);
        imp.remove();
      } catch (err) {
        alert(`Error importing profile: ${err.message}`);
      }
    });
  });

  $("#pm-btn-close").addEventListener("click", () => overlay.remove());
  overlay.addEventListener("click", (e) => {
    if (e.target === overlay) overlay.remove();
  });

  await reloadProfiles(initialProfileId, false);
}

function escapeHtml(str) {
  return String(str || "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}
