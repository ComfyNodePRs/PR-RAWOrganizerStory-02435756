/**
 * Client wrapper for RawOrganizerStory PromptServer REST API (/ros/api/*).
 */

const _elementsCache = new Map();
let _profilesCache = null;

async function requestJson(url, options = {}) {
  const res = await fetch(url, options);
  const data = await res.json().catch(() => ({ ok: false, error: `HTTP ${res.status}` }));
  if (!res.ok || data.ok === false) {
    throw new Error(data.error || `Request failed (${res.status})`);
  }
  return data;
}

export function invalidateElementsCache(projectId = null) {
  if (projectId) {
    _elementsCache.delete(projectId);
  } else {
    _elementsCache.clear();
  }
}

export async function getTaxonomy() {
  return requestJson("/ros/api/taxonomy");
}

export async function listProfiles({ forceRefresh = false } = {}) {
  if (!forceRefresh && _profilesCache) {
    return _profilesCache;
  }
  const data = await requestJson("/ros/api/profiles");
  _profilesCache = data.profiles || [];
  return _profilesCache;
}

export function invalidateProfilesCache() {
  _profilesCache = null;
}

export async function saveProfile(payload) {
  const data = await requestJson("/ros/api/profiles", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  invalidateProfilesCache();
  return data.profile;
}

export async function deleteProfile(profileId) {
  await requestJson(`/ros/api/profiles/${encodeURIComponent(profileId)}`, {
    method: "DELETE",
  });
  invalidateProfilesCache();
}

export function getExportProfileUrl(profileId) {
  return `/ros/api/profiles/${encodeURIComponent(profileId)}/export`;
}

export async function importProfileFile(file, collisionPolicy = "rename") {
  const fd = new FormData();
  fd.append("file", file);
  fd.append("collision_policy", collisionPolicy);
  const data = await requestJson("/ros/api/profiles/import", {
    method: "POST",
    body: fd,
  });
  invalidateProfilesCache();
  return data.report;
}

export async function importProfileJsonPayload(payload, collisionPolicy = "rename") {
  const data = await requestJson("/ros/api/profiles/import", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ payload, collision_policy: collisionPolicy }),
  });
  invalidateProfilesCache();
  return data.report;
}

export async function listProjects() {
  const data = await requestJson("/ros/api/projects");
  return data.projects || [];
}

export async function createProject(name, description = "") {
  const data = await requestJson("/ros/api/projects", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name, description }),
  });
  return data.project;
}

export async function updateProject(projectId, { name = null, description = null } = {}) {
  const payload = {};
  if (name !== null) payload.name = name;
  if (description !== null) payload.description = description;
  const data = await requestJson(`/ros/api/projects/${encodeURIComponent(projectId)}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return data.project;
}

export async function duplicateProject(projectId, name = "") {
  const data = await requestJson(`/ros/api/projects/${encodeURIComponent(projectId)}/duplicate`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(name ? { name } : {}),
  });
  return data.project;
}

export async function deleteProject(projectId) {
  await requestJson(`/ros/api/projects/${encodeURIComponent(projectId)}`, {
    method: "DELETE",
  });
  invalidateElementsCache(projectId);
}

export async function openStorageFolder(projectId = "") {
  return requestJson("/ros/api/open_folder", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ project_id: projectId || "" }),
  });
}

export async function listElements(projectId, { forceRefresh = false } = {}) {
  if (!projectId) return [];
  if (!forceRefresh && _elementsCache.has(projectId)) {
    return _elementsCache.get(projectId);
  }
  const data = await requestJson(`/ros/api/projects/${encodeURIComponent(projectId)}/elements`);
  const list = data.elements || [];
  _elementsCache.set(projectId, list);
  return list;
}

export async function saveElement(projectId, payload) {
  const data = await requestJson(`/ros/api/projects/${encodeURIComponent(projectId)}/elements`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  invalidateElementsCache(projectId);
  return data.element;
}

export async function deleteElement(projectId, code) {
  await requestJson(
    `/ros/api/projects/${encodeURIComponent(projectId)}/elements/${encodeURIComponent(code)}`,
    { method: "DELETE" }
  );
  invalidateElementsCache(projectId);
}

export async function uploadReference(
  projectId,
  code,
  file,
  { role = "", weight = 1.0, caption = "", replaceRole = false } = {}
) {
  const fd = new FormData();
  fd.append("file", file);
  if (role) fd.append("role", role);
  fd.append("weight", String(weight));
  if (caption) fd.append("caption", caption);
  if (replaceRole) fd.append("replace_role", "1");

  const data = await requestJson(
    `/ros/api/projects/${encodeURIComponent(projectId)}/elements/${encodeURIComponent(code)}/upload`,
    { method: "POST", body: fd }
  );
  invalidateElementsCache(projectId);
  return data.element;
}

export async function deleteReference(projectId, code, refId) {
  const data = await requestJson(
    `/ros/api/projects/${encodeURIComponent(projectId)}/elements/${encodeURIComponent(code)}/references/${encodeURIComponent(refId)}`,
    { method: "DELETE" }
  );
  invalidateElementsCache(projectId);
  return data.element;
}

export async function analyzeReference(
  projectId,
  code,
  { refId = "", existingDescription = "", clipHint = null, saveToElement = true } = {}
) {
  const body = {
    ref_id: refId || "",
    existing_description: existingDescription,
    save_to_element: saveToElement,
  };
  if (clipHint?.clip_name) body.clip_name = clipHint.clip_name;
  if (clipHint?.clip_type) body.clip_type = clipHint.clip_type;

  const data = await requestJson(
    `/ros/api/projects/${encodeURIComponent(projectId)}/elements/${encodeURIComponent(code)}/analyze`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }
  );
  invalidateElementsCache(projectId);
  return data;
}

export async function enhanceDescription(
  projectId,
  code,
  { text = "", clipHint = null, saveToElement = false } = {}
) {
  const body = {
    text,
    save_to_element: saveToElement,
  };
  if (clipHint?.clip_name) body.clip_name = clipHint.clip_name;
  if (clipHint?.clip_type) body.clip_type = clipHint.clip_type;

  const data = await requestJson(
    `/ros/api/projects/${encodeURIComponent(projectId)}/elements/${encodeURIComponent(code)}/enhance_description`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }
  );
  if (saveToElement) invalidateElementsCache(projectId);
  return data;
}

export async function analyzeImagePreview(
  file,
  {
    category = "CHR",
    role = "general",
    elementName = "",
    existingDescription = "",
    clipHint = null,
  } = {}
) {
  const fd = new FormData();
  fd.append("file", file);
  fd.append("category", category);
  fd.append("role", role);
  if (elementName) fd.append("element_name", elementName);
  if (existingDescription) fd.append("existing_description", existingDescription);
  if (clipHint?.clip_name) fd.append("clip_name", clipHint.clip_name);
  if (clipHint?.clip_type) fd.append("clip_type", clipHint.clip_type);

  return requestJson("/ros/api/analyze_image_preview", {
    method: "POST",
    body: fd,
  });
}

export function getAssetUrl(projectId, relPath, thumb = true) {
  const params = new URLSearchParams({ path: relPath, thumb: thumb ? "1" : "0" });
  return `/ros/api/projects/${encodeURIComponent(projectId)}/asset?${params.toString()}`;
}

export function getExportElementUrl(projectId, code, format = "json") {
  return `/ros/api/projects/${encodeURIComponent(projectId)}/elements/${encodeURIComponent(code)}/export?format=${encodeURIComponent(format)}`;
}

export function getExportProjectUrl(projectId) {
  return `/ros/api/projects/${encodeURIComponent(projectId)}/export`;
}

export async function importElementFile(projectId, file, collisionPolicy = "renumber") {
  const fd = new FormData();
  fd.append("file", file);
  fd.append("collision_policy", collisionPolicy);
  const data = await requestJson(
    `/ros/api/projects/${encodeURIComponent(projectId)}/import/element`,
    { method: "POST", body: fd }
  );
  invalidateElementsCache(projectId);
  return data.report;
}

export async function importElementJsonPayload(projectId, payload, collisionPolicy = "renumber") {
  const data = await requestJson(
    `/ros/api/projects/${encodeURIComponent(projectId)}/import/element`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ payload, collision_policy: collisionPolicy }),
    }
  );
  invalidateElementsCache(projectId);
  return data.report;
}

export async function importProjectZipFile(file, collisionPolicy = "renumber") {
  const fd = new FormData();
  fd.append("file", file);
  fd.append("collision_policy", collisionPolicy);
  const data = await requestJson("/ros/api/projects/import", {
    method: "POST",
    body: fd,
  });
  invalidateElementsCache();
  return data.report;
}
