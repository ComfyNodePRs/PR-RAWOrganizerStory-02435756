/**
 * Live category-colored syntax highlighter for ROS_StoryHub prompt textarea.
 * Renders a pixel-aligned mirrored backdrop behind the native <textarea> so every
 * @entity and +modifier token is colored by its Story Raw category (CHR, ENV, OBJ,
 * KFR, EXP, LIT, ANM, MOV, FRM, STY) with zero caret drift across zoom/pan/scroll.
 */

import { listElements } from "./ros_api.js";

export const CATEGORY_COLORS = {
  CHR: { fg: "#818cf8", bg: "rgba(129, 140, 248, 0.22)" },
  ENV: { fg: "#34d399", bg: "rgba(52, 211, 153, 0.22)" },
  OBJ: { fg: "#fbbf24", bg: "rgba(251, 191, 36, 0.24)" },
  KFR: { fg: "#22d3ee", bg: "rgba(34, 211, 238, 0.22)" },
  EXP: { fg: "#fb923c", bg: "rgba(251, 146, 60, 0.24)" },
  LIT: { fg: "#fde047", bg: "rgba(253, 224, 71, 0.20)" },
  ANM: { fg: "#f472b6", bg: "rgba(244, 114, 182, 0.22)" },
  MOV: { fg: "#38bdf8", bg: "rgba(56, 189, 248, 0.22)" },
  FRM: { fg: "#c084fc", bg: "rgba(192, 132, 252, 0.22)" },
  STY: { fg: "#fb7185", bg: "rgba(251, 113, 133, 0.22)" },
};

const STYLE_ID = "ros-highlighter-styles";
const _activeControllers = new Set();

function ensureStyles() {
  if (document.getElementById(STYLE_ID)) return;
  const style = document.createElement("style");
  style.id = STYLE_ID;
  style.textContent = `
    .ros-hl-backdrop {
      pointer-events: none !important;
      overflow: hidden !important;
      white-space: pre-wrap !important;
      word-wrap: break-word !important;
      overflow-wrap: break-word !important;
      color: var(--input-text, #eceef5);
      border-color: transparent !important;
      user-select: none !important;
    }
    .ros-hl-tok {
      border-radius: 3px;
      font-weight: inherit;
      padding: 0;
      margin: 0;
    }
    .ros-hl-unknown {
      color: #f87171;
      text-decoration: underline dotted #ef4444;
      background: rgba(239, 68, 68, 0.14);
      border-radius: 3px;
    }
    textarea.ros-hl-textarea {
      color: transparent !important;
      -webkit-text-fill-color: transparent !important;
      background: transparent !important;
      background-color: transparent !important;
      caret-color: var(--input-text, #f8fafc) !important;
    }
    textarea.ros-hl-textarea::selection {
      background: rgba(99, 102, 241, 0.42);
      color: transparent;
      -webkit-text-fill-color: transparent;
    }
    textarea.ros-hl-textarea::placeholder {
      color: var(--descrip-text, #9ca3af) !important;
      -webkit-text-fill-color: var(--descrip-text, #9ca3af) !important;
      opacity: 0.65;
    }
  `;
  document.head.appendChild(style);
}

function escapeHtml(str) {
  return String(str || "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function buildLookupMap(elements) {
  const map = new Map();
  for (const el of elements || []) {
    if (el.code) map.set(el.code.toLowerCase(), el);
    if (el.alias) map.set(el.alias.toLowerCase(), el);
  }
  return map;
}

function renderHighlightedHtml(text, lookup) {
  if (!text) return "";
  const regex = /([@+])([A-Za-z0-9][A-Za-z0-9_-]*)(?::([0-9]+(?:\.[0-9]+)?))?/g;
  let html = "";
  let lastIndex = 0;
  let match;

  while ((match = regex.exec(text)) !== null) {
    const start = match.index;
    const prevChar = start > 0 ? text[start - 1] : "";
    // Avoid highlighting inside emails (user@mail.com) or C++
    if (prevChar && /[A-Za-z0-9_@+]/.test(prevChar)) {
      continue;
    }

    html += escapeHtml(text.slice(lastIndex, start));
    const raw = match[0];
    const tokenKey = match[2].toLowerCase();
    const el = lookup.get(tokenKey);

    if (el && CATEGORY_COLORS[el.category]) {
      const col = CATEGORY_COLORS[el.category];
      html += `<span class="ros-hl-tok" style="color:${col.fg};background:${col.bg};">${escapeHtml(raw)}</span>`;
    } else if (lookup.size > 0) {
      html += `<span class="ros-hl-unknown">${escapeHtml(raw)}</span>`;
    } else {
      // Fallback color by prefix while elements load
      const fallback = match[1] === "@" ? CATEGORY_COLORS.CHR : CATEGORY_COLORS.STY;
      html += `<span class="ros-hl-tok" style="color:${fallback.fg};background:${fallback.bg};">${escapeHtml(raw)}</span>`;
    }

    lastIndex = start + raw.length;
  }

  html += escapeHtml(text.slice(lastIndex));
  if (text.endsWith("\n")) {
    html += "\u200b";
  }
  return html;
}

export function refreshAllPromptHighlights({ forceRefresh = false } = {}) {
  for (const ctrl of _activeControllers) {
    ctrl.refresh({ forceRefresh });
  }
}

export function attachPromptHighlighter(textarea, getProjectId) {
  if (!textarea || !textarea.parentElement) return null;
  if (textarea._rosHighlightController) {
    textarea._rosHighlightController.updateProjectResolver(getProjectId);
    textarea._rosHighlightController.refresh();
    return textarea._rosHighlightController;
  }

  ensureStyles();
  let resolveProjectId = getProjectId;
  let lookup = new Map();
  let lastProjectId = null;

  // Capture original computed background before making textarea transparent
  const initCs = window.getComputedStyle(textarea);
  const origBg =
    initCs.backgroundColor && initCs.backgroundColor !== "rgba(0, 0, 0, 0)" && initCs.backgroundColor !== "transparent"
      ? initCs.backgroundColor
      : "var(--comfy-input-bg, #1a1d26)";
  const origTextColor =
    initCs.color && initCs.color !== "rgba(0, 0, 0, 0)" ? initCs.color : "var(--input-text, #eceef5)";

  const backdrop = document.createElement("div");
  backdrop.className = "ros-hl-backdrop";
  backdrop.setAttribute("aria-hidden", "true");
  backdrop.style.backgroundColor = origBg;
  backdrop.style.color = origTextColor;

  textarea.classList.add("ros-hl-textarea");
  textarea.parentElement.insertBefore(backdrop, textarea);

  function syncGeometryAndTypography() {
    if (!document.body.contains(textarea)) {
      cleanup();
      return;
    }

    const cs = window.getComputedStyle(textarea);
    const taPos = cs.position;

    if (taPos === "absolute" || taPos === "fixed") {
      // Classic LiteGraph / ComfyUI canvas-positioned DOMWidget
      backdrop.style.position = taPos;
      backdrop.style.left = textarea.style.left || cs.left;
      backdrop.style.top = textarea.style.top || cs.top;
      backdrop.style.right = textarea.style.right || "auto";
      backdrop.style.bottom = textarea.style.bottom || "auto";
      backdrop.style.width = textarea.style.width || cs.width;
      backdrop.style.height = textarea.style.height || cs.height;
      backdrop.style.transform = textarea.style.transform || cs.transform;
      backdrop.style.transformOrigin = textarea.style.transformOrigin || cs.transformOrigin;
      const z = parseInt(cs.zIndex, 10);
      backdrop.style.zIndex = Number.isFinite(z) ? String(z) : "0";
    } else {
      // Vue Nodes 2.0 / flow-positioned textarea inside a container
      const parent = textarea.parentElement;
      if (parent && window.getComputedStyle(parent).position === "static") {
        parent.style.position = "relative";
      }
      if (taPos === "static") {
        textarea.style.position = "relative";
      }
      textarea.style.zIndex = "2";
      backdrop.style.position = "absolute";
      backdrop.style.left = `${textarea.offsetLeft}px`;
      backdrop.style.top = `${textarea.offsetTop}px`;
      backdrop.style.width = `${textarea.offsetWidth}px`;
      backdrop.style.height = `${textarea.offsetHeight}px`;
      backdrop.style.transform = "none";
      backdrop.style.zIndex = "1";
    }

    backdrop.style.display = cs.display === "none" ? "none" : "block";
    backdrop.style.visibility = cs.visibility;
    backdrop.style.opacity = cs.opacity;
    backdrop.style.boxSizing = cs.boxSizing;
    backdrop.style.fontFamily = cs.fontFamily;
    backdrop.style.fontSize = cs.fontSize;
    backdrop.style.fontWeight = cs.fontWeight;
    backdrop.style.fontStyle = cs.fontStyle;
    backdrop.style.lineHeight = cs.lineHeight;
    backdrop.style.letterSpacing = cs.letterSpacing;
    backdrop.style.wordSpacing = cs.wordSpacing;
    backdrop.style.textAlign = cs.textAlign;
    backdrop.style.tabSize = cs.tabSize;
    backdrop.style.paddingTop = cs.paddingTop;
    backdrop.style.paddingRight = cs.paddingRight;
    backdrop.style.paddingBottom = cs.paddingBottom;
    backdrop.style.paddingLeft = cs.paddingLeft;
    backdrop.style.borderStyle = "solid";
    backdrop.style.borderTopWidth = cs.borderTopWidth;
    backdrop.style.borderRightWidth = cs.borderRightWidth;
    backdrop.style.borderBottomWidth = cs.borderBottomWidth;
    backdrop.style.borderLeftWidth = cs.borderLeftWidth;
    backdrop.style.borderRadius = cs.borderRadius;
    backdrop.scrollTop = textarea.scrollTop;
    backdrop.scrollLeft = textarea.scrollLeft;
  }

  function renderText() {
    backdrop.innerHTML = renderHighlightedHtml(textarea.value || "", lookup);
    backdrop.scrollTop = textarea.scrollTop;
    backdrop.scrollLeft = textarea.scrollLeft;
  }

  async function refresh({ forceRefresh = false } = {}) {
    if (!document.body.contains(textarea)) {
      cleanup();
      return;
    }
    const pid = resolveProjectId ? resolveProjectId() : "";
    if (pid && (forceRefresh || pid !== lastProjectId || lookup.size === 0)) {
      lastProjectId = pid;
      try {
        const els = await listElements(pid, { forceRefresh });
        lookup = buildLookupMap(els);
      } catch {
        // keep last known lookup
      }
    }
    syncGeometryAndTypography();
    renderText();
  }

  const onInput = () => {
    syncGeometryAndTypography();
    renderText();
  };
  const onScroll = () => {
    backdrop.scrollTop = textarea.scrollTop;
    backdrop.scrollLeft = textarea.scrollLeft;
  };

  textarea.addEventListener("input", onInput);
  textarea.addEventListener("change", onInput);
  textarea.addEventListener("scroll", onScroll);

  const mutObs = new MutationObserver(() => syncGeometryAndTypography());
  mutObs.observe(textarea, { attributes: true, attributeFilter: ["style", "class"] });

  let resObs = null;
  if (typeof ResizeObserver !== "undefined") {
    resObs = new ResizeObserver(() => syncGeometryAndTypography());
    resObs.observe(textarea);
  }

  function cleanup() {
    textarea.removeEventListener("input", onInput);
    textarea.removeEventListener("change", onInput);
    textarea.removeEventListener("scroll", onScroll);
    mutObs.disconnect();
    if (resObs) resObs.disconnect();
    backdrop.remove();
    _activeControllers.delete(controller);
    delete textarea._rosHighlightController;
  }

  const controller = {
    refresh,
    renderText,
    syncGeometryAndTypography,
    cleanup,
    updateProjectResolver(fn) {
      resolveProjectId = fn;
    },
  };

  textarea._rosHighlightController = controller;
  _activeControllers.add(controller);

  // Initial sync + load elements
  syncGeometryAndTypography();
  renderText();
  refresh();

  return controller;
}
