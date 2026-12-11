/**
 * ComfyUI Frontend Extension entrypoint for RawOrganizerStory (v1.0.0).
 * Wires:
 *   - NOD-01 (ROS_StoryHub): Story Raw Manager button (UI-02), @/+ autocomplete (UI-01),
 *     category syntax highlighter, '/' Radial Dial (UI-05), and live story_mode sync.
 *   - NOD-02 (ROS_LLMEnhancer): Profile & System Prompt JSON Manager (UI-06), auto system_prompt
 *     loading on target_profile change, and widget auto-migration.
 *   - Global ComfyUI: '/' Radial Dial in text fields (UI-05), right-click selected text capture
 *     (UI-04A), and right-click image capture on any image node / preview <img> (UI-04B).
 */

import { app } from "../../scripts/app.js";
import { invalidateElementsCache, listElements, listProfiles, listProjects } from "./ros_api.js";
import { attachAutocomplete } from "./ros_autocomplete.js";
import { attachPromptHighlighter, refreshAllPromptHighlights } from "./ros_highlighter.js";
import { isStoryRawManagerOpen, openStoryRawManager, toggleStoryRawManager } from "./ros_manager.js";
import { openProfileManager } from "./ros_profile_manager.js";
import { installGlobalQuickCapture, openQuickImageCapture } from "./ros_quick_capture.js";
import { attachSlashDial } from "./ros_radial_dial.js";

const BTN_STORY_LABEL = "📖 Open Story Raw Manager";
const OLD_BTN_LABEL = "📖 Abrir Story Raw Manager";
const OLD_BIBLE_BTN_LABEL = "📖 Abrir Story Bible Manager (UI-02)";
const BTN_PROFILES_LABEL = "⚙ Manage JSON Profiles (UI-06)";
const OLD_PROFILES_LABEL = "⚙ Gestionar Perfiles JSON (UI-06)";
const PROMPT_PLACEHOLDER_HINT = "Use @ for entities";

function isStoryHubNode(node) {
  return Boolean(node && (node.comfyClass === "ROS_StoryHub" || node.type === "ROS_StoryHub"));
}

function isEnhancerNode(node) {
  return Boolean(node && (node.comfyClass === "ROS_LLMEnhancer" || node.type === "ROS_LLMEnhancer"));
}

function getStoryHubNodes() {
  return (app.graph?._nodes || []).filter(isStoryHubNode);
}

function getEnhancerNodes() {
  return (app.graph?._nodes || []).filter(isEnhancerNode);
}

function getProjectIdFromNode(node) {
  const w = node?.widgets?.find((item) => item.name === "project_id");
  return w ? String(w.value || "") : "";
}

function getDefaultActiveProjectId() {
  const selected = Object.values(app.canvas?.selected_nodes || {}).find(isStoryHubNode);
  if (selected) return getProjectIdFromNode(selected);
  const hubs = getStoryHubNodes();
  return hubs.length ? getProjectIdFromNode(hubs[0]) : "";
}

function makeWidgetSyncer(node, widgetName = "prompt") {
  return (newValue) => {
    const pw = node?.widgets?.find((item) => item.name === widgetName);
    if (!pw) return;
    pw.value = newValue;
    if (typeof pw.callback === "function") {
      try {
        pw.callback(newValue, app.canvas, node, [0, 0], null);
      } catch {
        // ignore callback signature differences
      }
    }
    app.graph?.setDirtyCanvas?.(true, true);
  };
}

function setTextareaWidgetValue(node, widgetName, newValue) {
  const w = node?.widgets?.find((item) => item.name === widgetName);
  if (!w) return;
  w.value = newValue;

  const ta =
    (w.inputEl && w.inputEl.tagName === "TEXTAREA" && w.inputEl) ||
    (w.element?.tagName === "TEXTAREA" ? w.element : w.element?.querySelector?.("textarea")) ||
    null;

  if (ta) {
    const proto = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, "value");
    if (proto && proto.set) {
      proto.set.call(ta, newValue);
    } else {
      ta.value = newValue;
    }
    ta.dispatchEvent(new InputEvent("input", { bubbles: true, inputType: "insertReplacementText", data: newValue }));
    ta.dispatchEvent(new Event("change", { bubbles: true }));
  }

  if (typeof w.callback === "function") {
    try {
      w.callback(newValue, app.canvas, node, [0, 0], null);
    } catch {
      // ignore
    }
  }
  app.graph?.setDirtyCanvas?.(true, true);
}

// =========================================================================
// NOD-02 (ROS_LLMEnhancer) PROFILE SYNC & UI-06 PROFILE MANAGER
// =========================================================================
async function loadSystemPromptForProfile(node, profileId, { forceRefresh = false, forceUpdate = false } = {}) {
  if (!profileId) return;
  if (!forceUpdate && node._rosLastSyncedProfile === profileId) return;
  node._rosLastSyncedProfile = profileId;
  try {
    const profiles = await listProfiles({ forceRefresh });
    const found = profiles.find((p) => p.profile_id === profileId);
    const sysPrompt = found?.text_treatment?.system_prompt;
    if (typeof sysPrompt === "string") {
      setTextareaWidgetValue(node, "system_prompt", sysPrompt);
    }
  } catch (err) {
    console.warn("[RawOrganizerStory] Error loading profile system_prompt:", err);
  }
}

function syncAllEnhancerProfiles(profiles, activeId = null) {
  const ids = (profiles || []).map((p) => p.profile_id);
  if (!ids.length) return;
  for (const node of getEnhancerNodes()) {
    const pw = node.widgets?.find((w) => w.name === "target_profile");
    if (!pw) continue;
    pw.options = pw.options || {};
    pw.options.values = [...ids];
    if (activeId && ids.includes(activeId) && pw.value === activeId) {
      loadSystemPromptForProfile(node, activeId, { forceRefresh: false, forceUpdate: true });
    } else if (!ids.includes(pw.value)) {
      pw.value = ids[0];
      loadSystemPromptForProfile(node, pw.value, { forceRefresh: false, forceUpdate: true });
    }
  }
  app.graph?.setDirtyCanvas?.(true, true);
}

function sanitizeEnhancerWidgets(node) {
  if (!isEnhancerNode(node) || !Array.isArray(node.widgets)) return;
  const byName = Object.fromEntries(node.widgets.map((w) => [w.name, w]));

  let migrated = false;
  if (byName.temperature && (typeof byName.temperature.value !== "number" || Number.isNaN(byName.temperature.value))) {
    byName.temperature.value = 0.35;
    migrated = true;
  }
  if (byName.max_new_tokens && (typeof byName.max_new_tokens.value !== "number" || Number.isNaN(byName.max_new_tokens.value))) {
    byName.max_new_tokens.value = 768;
    migrated = true;
  }
  if (byName.seed && (typeof byName.seed.value !== "number" || Number.isNaN(byName.seed.value))) {
    byName.seed.value = 0;
    migrated = true;
  }
  if (byName.use_cache && typeof byName.use_cache.value !== "boolean") {
    byName.use_cache.value = true;
    migrated = true;
  }
  if (byName.force_refresh && typeof byName.force_refresh.value !== "boolean") {
    byName.force_refresh.value = false;
    migrated = true;
  }
  if (byName.unload_after_run && typeof byName.unload_after_run.value !== "boolean") {
    byName.unload_after_run.value = true;
    migrated = true;
  }
  for (const comboName of ["target_profile", "engine", "local_model", "device", "quantization"]) {
    const w = byName[comboName];
    const vals = w?.options?.values;
    if (w && Array.isArray(vals) && vals.length && !vals.includes(w.value)) {
      w.value = vals[0];
      migrated = true;
    }
  }
  if (migrated && byName.target_profile?.value) {
    loadSystemPromptForProfile(node, byName.target_profile.value, { forceUpdate: true });
    app.graph?.setDirtyCanvas?.(true, true);
  }
}

function ensureEnhancerProfileButton(node) {
  const oldBtn = node.widgets?.find((w) => w.name === OLD_PROFILES_LABEL);
  if (oldBtn) {
    oldBtn.name = BTN_PROFILES_LABEL;
    oldBtn.label = BTN_PROFILES_LABEL;
  }
  if (!node.widgets?.some((w) => w.name === BTN_PROFILES_LABEL)) {
    const btn = node.addWidget("button", BTN_PROFILES_LABEL, null, () => {
      const pw = node.widgets?.find((w) => w.name === "target_profile");
      openProfileManager({
        initialProfileId: pw?.value || null,
        onProfilesChanged: (profiles, selectedId) => syncAllEnhancerProfiles(profiles, selectedId),
      });
    });
    btn.serialize = false;
  }
}

function hookEnhancerProfileSync(node) {
  if (!isEnhancerNode(node)) return;
  ensureEnhancerProfileButton(node);
  if (node._rosProfileSyncHooked) return;
  const profileWidget = node.widgets?.find((w) => w.name === "target_profile");
  if (!profileWidget) return;
  node._rosProfileSyncHooked = true;
  node._rosLastSyncedProfile = profileWidget.value;

  const origCallback = profileWidget.callback;
  profileWidget.callback = function (value) {
    const ret = origCallback ? origCallback.apply(this, arguments) : undefined;
    loadSystemPromptForProfile(node, value);
    return ret;
  };
}

// =========================================================================
// NOD-01 (ROS_StoryHub) TEXTAREA, STORY MODE, AUTOCOMPLETE, HIGHLIGHTER & '/' DIAL
// =========================================================================
function findPromptTextareaForNode(node) {
  const pw = node?.widgets?.find((item) => item.name === "prompt");
  if (pw?.inputEl && pw.inputEl.tagName === "TEXTAREA") return pw.inputEl;
  if (pw?.element) {
    if (pw.element.tagName === "TEXTAREA") return pw.element;
    const nested = pw.element.querySelector?.("textarea");
    if (nested) return nested;
  }
  if (node?.id != null) {
    const vueNodeEl = document.querySelector(`[data-node-id="${node.id}"]`);
    const vueTa = vueNodeEl?.querySelector?.("textarea");
    if (vueTa) return vueTa;
  }
  return null;
}

function resolveStoryHubNodeForTextarea(ta) {
  if (!ta || ta.tagName !== "TEXTAREA") return null;
  if (ta.closest?.("#ros-manager-overlay, #ros-profile-manager-overlay, .ros-qc-overlay")) return null;

  const hubNodes = getStoryHubNodes();
  if (!hubNodes.length) return null;

  for (const node of hubNodes) {
    const pw = node.widgets?.find((item) => item.name === "prompt");
    if (!pw) continue;
    if (pw.inputEl === ta || pw.element === ta || pw.element?.contains?.(ta)) {
      return node;
    }
  }

  const nodeWrap = ta.closest?.("[data-node-id]");
  if (nodeWrap) {
    const nid = Number(nodeWrap.getAttribute("data-node-id"));
    const candidate = app.graph?.getNodeById?.(nid);
    if (isStoryHubNode(candidate)) return candidate;
  }

  if ((ta.placeholder || "").includes(PROMPT_PLACEHOLDER_HINT)) {
    const selected = Object.values(app.canvas?.selected_nodes || {}).find(isStoryHubNode);
    return selected || hubNodes[0];
  }

  const selectedHubs = Object.values(app.canvas?.selected_nodes || {}).filter(isStoryHubNode);
  if (selectedHubs.length === 1) {
    const inComfyCanvas =
      ta.classList.contains("comfy-multiline-input") ||
      Boolean(ta.closest?.(".litegraph, .comfy-vue-node, .p-textarea, [class*='node'], [class*='widget']"));
    if (inComfyCanvas) return selectedHubs[0];
  }

  return null;
}

function attachToStoryHubIfReady(node) {
  const ta = findPromptTextareaForNode(node);
  if (!ta) return false;
  const getPid = () => getProjectIdFromNode(node);
  const syncer = makeWidgetSyncer(node, "prompt");
  attachAutocomplete(ta, getPid, syncer);
  attachPromptHighlighter(ta, getPid);
  attachSlashDial(ta, getPid, syncer);
  return true;
}

async function syncStoryModeDropdown(node, { forceRefresh = false } = {}) {
  if (!isStoryHubNode(node)) return;
  const sw = node.widgets?.find((item) => item.name === "story_mode");
  if (!sw) return;
  const projectId = getProjectIdFromNode(node);
  if (!projectId) return;

  try {
    const els = await listElements(projectId, { forceRefresh });
    const storyOptions = ["off", "by_count"];
    for (const el of els) {
      if (el.category === "KFR") {
        storyOptions.push(`${el.code} | ${el.alias || el.code} — ${el.name}`);
      }
    }
    sw.options = sw.options || {};
    sw.options.values = storyOptions;
    if (!storyOptions.includes(sw.value)) {
      const curCode = String(sw.value || "").split("|")[0].trim().toUpperCase();
      const matched = curCode ? storyOptions.find((opt) => opt.startsWith(`${curCode} |`)) : null;
      sw.value = matched || "off";
    }
    app.graph?.setDirtyCanvas?.(true, true);
  } catch (err) {
    console.warn("[RawOrganizerStory] Error syncing story_mode dropdown:", err);
  }
}

function syncAllStoryHubModes({ forceRefresh = false } = {}) {
  for (const node of getStoryHubNodes()) {
    syncStoryModeDropdown(node, { forceRefresh });
  }
}

function hookStoryHubProjectSync(node) {
  if (!isStoryHubNode(node) || node._rosProjectSyncHooked) return;
  const pw = node.widgets?.find((w) => w.name === "project_id");
  if (!pw) return;
  node._rosProjectSyncHooked = true;
  const origCb = pw.callback;
  pw.callback = function () {
    const ret = origCb ? origCb.apply(this, arguments) : undefined;
    syncStoryModeDropdown(node, { forceRefresh: true });
    refreshAllPromptHighlights({ forceRefresh: true });
    return ret;
  };
}

function syncProjectDropdowns(projectIds, activeId = null, { selectActive = false, targetNode = null } = {}) {
  for (const node of getStoryHubNodes()) {
    const w = node.widgets?.find((item) => item.name === "project_id");
    if (!w) continue;
    const prevValue = w.value;
    if (Array.isArray(projectIds) && projectIds.length) {
      w.options = w.options || {};
      w.options.values = [...projectIds];
      const isTarget = !targetNode || targetNode === node;
      if (activeId && projectIds.includes(activeId) && ((selectActive && isTarget) || !projectIds.includes(w.value))) {
        w.value = activeId;
      } else if (!projectIds.includes(w.value)) {
        w.value = projectIds[0];
      }
    }
    if (w.value !== prevValue) {
      node.onWidgetChanged?.(w.name, w.value, prevValue, w);
      node.setDirtyCanvas?.(true, true);
    }
    syncStoryModeDropdown(node, { forceRefresh: true });
  }
  refreshAllPromptHighlights({ forceRefresh: true });
  app.graph?.setDirtyCanvas?.(true, true);
}

function getConnectedClipHint(node) {
  const extractFromNode = (srcNode) => {
    if (!srcNode?.widgets) return null;
    const cname = srcNode.widgets.find((w) => w.name === "clip_name")?.value;
    const ctype = srcNode.widgets.find((w) => w.name === "type")?.value;
    if (cname) return { clip_name: String(cname), clip_type: String(ctype || "stable_diffusion") };
    return null;
  };

  const inspectInputPin = (targetNode, pinName) => {
    const inp = targetNode?.inputs?.find((i) => i.name === pinName);
    if (!inp || inp.link == null) return null;
    const link = app.graph?.links?.[inp.link];
    if (!link) return null;
    const origin = app.graph?.getNodeById?.(link.origin_id);
    return extractFromNode(origin);
  };

  const direct = inspectInputPin(node, "clip");
  if (direct) return direct;

  for (const h of getStoryHubNodes()) {
    const hint = inspectInputPin(h, "clip");
    if (hint) return hint;
  }

  for (const n of getEnhancerNodes()) {
    const hint = inspectInputPin(n, "llm_clip");
    if (hint) return hint;
  }
  return null;
}

function notifyAllElementsChanged() {
  invalidateElementsCache();
  syncAllStoryHubModes({ forceRefresh: true });
  refreshAllPromptHighlights({ forceRefresh: true });
}

function sanitizeStoryHubOutputs(node) {
  if (!isStoryHubNode(node) || !Array.isArray(node.outputs)) return;
  if (typeof node.removeOutput !== "function") return;
  let removed = false;
  for (let i = node.outputs.length - 1; i >= 0; i--) {
    const outName = node.outputs[i]?.name;
    if (outName === "start_frame" || outName === "end_frame") {
      node.removeOutput(i);
      removed = true;
    }
  }
  if (removed) {
    if (typeof node.computeSize === "function" && typeof node.setSize === "function") {
      node.setSize(node.computeSize());
    }
    app.graph?.setDirtyCanvas?.(true, true);
  }
}

function ensureStoryHubButton(node) {
  const oldBtn = node.widgets?.find((w) => w.name === OLD_BTN_LABEL || w.name === OLD_BIBLE_BTN_LABEL);
  if (oldBtn) {
    oldBtn.name = BTN_STORY_LABEL;
    oldBtn.label = BTN_STORY_LABEL;
  }
  if (!node.widgets?.some((w) => w.name === BTN_STORY_LABEL)) {
    const btn = node.addWidget("button", BTN_STORY_LABEL, null, () => {
      openStoryRawManager(buildStoryManagerOptions(node));
    });
    btn.serialize = false;
  }
}

let _globalDelegationInstalled = false;
let _globalDockInstalled = false;

function buildStoryManagerOptions(node = null) {
  return {
    initialProjectId: node ? getProjectIdFromNode(node) : getDefaultActiveProjectId(),
    getClipHint: () => getConnectedClipHint(node),
    onProjectsChanged: (ids, activeId, meta = {}) => {
      invalidateElementsCache();
      syncProjectDropdowns(ids, activeId, {
        selectActive: Boolean(meta?.selectActive),
        targetNode: node,
      });
    },
    onElementsChanged: notifyAllElementsChanged,
  };
}

function installGlobalStoryManagerDock() {
  if (_globalDockInstalled) return;
  _globalDockInstalled = true;

  const STYLE_ID = "ros-global-dock-styles";
  if (!document.getElementById(STYLE_ID)) {
    const style = document.createElement("style");
    style.id = STYLE_ID;
    style.textContent = `
      #ros-global-dock-btn {
        position: fixed;
        right: 18px;
        bottom: 18px;
        z-index: 10042;
        display: inline-flex;
        align-items: center;
        gap: 8px;
        padding: 9px 14px;
        border-radius: 10px;
        border: 1px solid rgba(129, 140, 248, 0.55);
        background: var(--comfy-menu-bg, rgba(25, 27, 34, 0.94));
        color: var(--input-text, #eceef5);
        font-family: system-ui, -apple-system, sans-serif;
        font-size: 12px;
        font-weight: 600;
        cursor: pointer;
        user-select: none;
        box-shadow: 0 10px 28px rgba(0, 0, 0, 0.55);
        backdrop-filter: blur(6px);
        transition: transform 0.14s ease, border-color 0.14s ease, background-color 0.14s ease, box-shadow 0.14s ease;
      }
      #ros-global-dock-btn:hover {
        transform: translateY(-1px);
        border-color: #a5b4fc;
        box-shadow: 0 14px 32px rgba(79, 70, 229, 0.35);
      }
      #ros-global-dock-btn.is-open {
        background: #4f46e5;
        border-color: #818cf8;
        color: #ffffff;
      }
    `;
    document.head.appendChild(style);
  }

  let btn = document.getElementById("ros-global-dock-btn");
  if (!btn) {
    btn = document.createElement("button");
    btn.id = "ros-global-dock-btn";
    btn.type = "button";
    document.body.appendChild(btn);
  }

  const syncVisualState = (isOpen) => {
    btn.classList.toggle("is-open", Boolean(isOpen));
    btn.textContent = isOpen ? "✕ Close Story Raw" : "📖 Story Raw Manager";
    btn.title = isOpen ? "Close Story Raw Manager panel" : "Open Story Raw Manager panel";
    btn.setAttribute("aria-expanded", isOpen ? "true" : "false");
  };

  syncVisualState(isStoryRawManagerOpen());
  window.addEventListener("ros-manager-state-changed", (e) => {
    syncVisualState(Boolean(e?.detail?.open));
  });

  btn.addEventListener("click", async () => {
    await toggleStoryRawManager(buildStoryManagerOptions(null));
  });
}

function installGlobalTextareaDelegation() {
  if (_globalDelegationInstalled) return;
  _globalDelegationInstalled = true;

  const handleTarget = (target, triggerEval) => {
    if (!target || target.tagName !== "TEXTAREA") return;
    if (target.closest?.("#ros-manager-overlay, #ros-profile-manager-overlay, .ros-qc-overlay")) return;

    const hubNode = resolveStoryHubNodeForTextarea(target);
    if (hubNode) {
      const wasAttached = Boolean(target._rosAutocompleteController);
      const getPid = () => getProjectIdFromNode(hubNode);
      const syncer = makeWidgetSyncer(hubNode, "prompt");
      const ctrl = attachAutocomplete(target, getPid, syncer);
      attachPromptHighlighter(target, getPid);
      attachSlashDial(target, getPid, syncer);
      if (triggerEval && !wasAttached && ctrl) {
        ctrl.evaluate();
      }
      return;
    }

    // UI-05: Enable '/' Radial Dial across ANY ComfyUI canvas text field as well
    const inComfyUi =
      target.classList.contains("comfy-multiline-input") ||
      Boolean(target.closest?.(".litegraph, .comfy-vue-node, .p-textarea, [class*='node'], [class*='widget']"));
    if (inComfyUi) {
      attachSlashDial(target, getDefaultActiveProjectId, null);
    }
  };

  document.addEventListener("focusin", (e) => handleTarget(e.target, false), true);
  document.addEventListener("input", (e) => handleTarget(e.target, true), true);
}

app.registerExtension({
  name: "RawOrganizerStory.UI",

  async setup() {
    installGlobalTextareaDelegation();
    installGlobalStoryManagerDock();
    installGlobalQuickCapture({
      getDefaultProjectId: getDefaultActiveProjectId,
      getClipHint: () => getConnectedClipHint(null),
      onCreated: notifyAllElementsChanged,
    });
  },

  async nodeCreated(node) {
    if (isEnhancerNode(node)) {
      hookEnhancerProfileSync(node);
      return;
    }
    if (!isStoryHubNode(node)) return;
    sanitizeStoryHubOutputs(node);
    ensureStoryHubButton(node);
    hookStoryHubProjectSync(node);
    syncStoryModeDropdown(node);
    if (!attachToStoryHubIfReady(node)) {
      setTimeout(() => attachToStoryHubIfReady(node), 150);
      setTimeout(() => attachToStoryHubIfReady(node), 600);
    }
  },

  async beforeRegisterNodeDef(nodeType, nodeData) {
    // UI-04B: Inject "🖼 Add image to Story Raw..." on right-click of ANY node with images
    const origAnyMenu = nodeType.prototype.getExtraMenuOptions;
    nodeType.prototype.getExtraMenuOptions = function (canvas, options) {
      if (origAnyMenu) origAnyMenu.apply(this, arguments);

      if (Array.isArray(this.imgs) && this.imgs.length > 0) {
        const imgIdx = typeof this.imageIndex === "number" && this.imgs[this.imageIndex] ? this.imageIndex : 0;
        const imgEl = this.imgs[imgIdx];
        if (imgEl?.src) {
          options.push(null, {
            content: "🖼 Add image to Story Raw...",
            callback: () => {
              const url = imgEl.src;
              let fname = "comfy_image.png";
              try {
                const params = new URL(url, window.location.origin).searchParams;
                fname = params.get("filename") || fname;
              } catch {
                // keep default
              }
              const mx = canvas?.last_mouse_position?.[0] ?? window.innerWidth / 2;
              const my = canvas?.last_mouse_position?.[1] ?? window.innerHeight / 2;
              openQuickImageCapture({
                imageUrl: url,
                filename: fname,
                x: mx,
                y: my,
                defaultProjectId: getDefaultActiveProjectId(),
                getClipHint: () => getConnectedClipHint(null),
                onCreated: notifyAllElementsChanged,
              });
            },
          });
        }
      }
    };

    if (nodeData.name === "ROS_LLMEnhancer") {
      const origOnCreated = nodeType.prototype.onNodeCreated;
      nodeType.prototype.onNodeCreated = function () {
        const ret = origOnCreated ? origOnCreated.apply(this, arguments) : undefined;
        hookEnhancerProfileSync(this);
        return ret;
      };

      const origOnCfg = nodeType.prototype.onConfigure;
      nodeType.prototype.onConfigure = function () {
        const ret = origOnCfg ? origOnCfg.apply(this, arguments) : undefined;
        sanitizeEnhancerWidgets(this);
        hookEnhancerProfileSync(this);
        return ret;
      };

      const origOnWidgetChanged = nodeType.prototype.onWidgetChanged;
      nodeType.prototype.onWidgetChanged = function (name, value) {
        const ret = origOnWidgetChanged ? origOnWidgetChanged.apply(this, arguments) : undefined;
        if (name === "target_profile") {
          loadSystemPromptForProfile(this, value);
        }
        return ret;
      };

      const origMenu = nodeType.prototype.getExtraMenuOptions;
      nodeType.prototype.getExtraMenuOptions = function (_, options) {
        if (origMenu) origMenu.apply(this, arguments);
        options.push(
          null,
          {
            content: BTN_PROFILES_LABEL,
            callback: () => {
              const pw = this.widgets?.find((w) => w.name === "target_profile");
              openProfileManager({
                initialProfileId: pw?.value || null,
                onProfilesChanged: (profiles, selectedId) => syncAllEnhancerProfiles(profiles, selectedId),
              });
            },
          },
          {
            content: "↺ Restore system_prompt from selected profile",
            callback: () => {
              const pw = this.widgets?.find((w) => w.name === "target_profile");
              if (pw?.value) {
                loadSystemPromptForProfile(this, pw.value, { forceRefresh: true, forceUpdate: true });
              }
            },
          }
        );
      };
      return;
    }

    if (nodeData.name !== "ROS_StoryHub") return;

    const origOnNodeCreated = nodeType.prototype.onNodeCreated;
    nodeType.prototype.onNodeCreated = function () {
      const ret = origOnNodeCreated ? origOnNodeCreated.apply(this, arguments) : undefined;
      sanitizeStoryHubOutputs(this);
      ensureStoryHubButton(this);
      hookStoryHubProjectSync(this);
      syncStoryModeDropdown(this);
      if (!attachToStoryHubIfReady(this)) {
        setTimeout(() => attachToStoryHubIfReady(this), 150);
        setTimeout(() => attachToStoryHubIfReady(this), 600);
      }
      return ret;
    };

    const origOnConfigure = nodeType.prototype.onConfigure;
    nodeType.prototype.onConfigure = function () {
      const ret = origOnConfigure ? origOnConfigure.apply(this, arguments) : undefined;
      sanitizeStoryHubOutputs(this);
      ensureStoryHubButton(this);
      hookStoryHubProjectSync(this);
      setTimeout(() => {
        sanitizeStoryHubOutputs(this);
        attachToStoryHubIfReady(this);
        syncStoryModeDropdown(this, { forceRefresh: true });
      }, 150);
      return ret;
    };

    const origHubWidgetChanged = nodeType.prototype.onWidgetChanged;
    nodeType.prototype.onWidgetChanged = function (name) {
      const ret = origHubWidgetChanged ? origHubWidgetChanged.apply(this, arguments) : undefined;
      if (name === "project_id") {
        syncStoryModeDropdown(this, { forceRefresh: true });
        refreshAllPromptHighlights({ forceRefresh: true });
      }
      return ret;
    };

    const origHubMenu = nodeType.prototype.getExtraMenuOptions;
    nodeType.prototype.getExtraMenuOptions = function (_, options) {
      if (origHubMenu) origHubMenu.apply(this, arguments);
      options.push(
        null,
        {
          content: BTN_STORY_LABEL,
          callback: () => {
            openStoryRawManager(buildStoryManagerOptions(this));
          },
        },
        {
          content: "↻ Refresh projects & Story list",
          callback: async () => {
            invalidateElementsCache();
            const projects = await listProjects();
            syncProjectDropdowns(projects.map((p) => p.folder_id));
          },
        }
      );
    };
  },
});
