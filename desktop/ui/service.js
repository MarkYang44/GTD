// Everything that talks to the native host or the Python service: boot, polling, the background history
// loader and task actions. Views only read `state`; they never fetch on their own.
import { formatError } from "./strings.js";
import { save } from "./prefs.js";
import { state, update } from "./store.js";

const COUNT_KEYS = ["total", "active", "queued", "paused", "completed", "failed", "cancelled"];
const ACTION_CHUNK = 100;

export function invoke(command, args) {
  if (!window.__TAURI__?.core?.invoke) {
    return Promise.reject(new Error("Open this workspace in GTD Desktop."));
  }
  return window.__TAURI__.core.invoke(command, args);
}

export function api(path, body) {
  return invoke("api", body === undefined ? { path } : { path, body });
}

function applySettings(s, settings) {
  s.settings = settings;
  s.language = settings.language === "zh" ? "zh" : "en";
}

let poll = null;
let pollTimer = null;
let loader = null;

export async function boot() {
  clearTimeout(pollTimer);
  update(s => {
    s.booting = true;
    if (s.connection !== "unavailable") s.connection = "starting";
  });
  try {
    const [settings, capabilities] = await Promise.all([api("/api/desktop/settings"), api("/api/capabilities")]);
    update(s => {
      s.capabilities = capabilities;
      s.connection = "ready";
      s.connectionError = "";
      s.booting = false;
      applySettings(s, settings);
    });
    void invoke("renderer_ready", {}).catch(() => {});
    await refresh();
  } catch (error) {
    update(s => {
      s.booting = false;
      s.connection = "unavailable";
      s.connectionError = formatError(error, s.language);
    });
  }
}

const busyBatch = batch => Boolean(batch.active || batch.queued);

export function refresh() {
  if (state.connection !== "ready") return Promise.resolve();
  if (poll) return poll;
  clearTimeout(pollTimer);
  poll = pollOnce()
    .then(() => {
      if (state.pollError) update(s => { s.pollError = false; });
    })
    .catch(() => {
      if (!state.pollError) update(s => { s.pollError = true; });
    })
    .finally(() => {
      poll = null;
      if (!document.hidden) pollTimer = setTimeout(refresh, state.batches.some(busyBatch) ? 1000 : 4000);
    });
  return poll;
}

document.addEventListener("visibilitychange", () => {
  clearTimeout(pollTimer);
  if (!document.hidden) refresh();
});

// A finished snapshot stays valid until its summary moves (a retry or redownload changes the counts).
function isStale(summary) {
  const saved = state.snapshots.get(summary.id);
  if (!saved || state.stale.has(summary.id)) return true;
  if (busyBatch(summary) || busyBatch(saved)) return true;
  return COUNT_KEYS.some(key => key in saved && (saved[key] || 0) !== (summary[key] || 0));
}

// Older interrupted tasks retain their failed attempt in history, but are ready to resume.
function recovery(batch) {
  if (!batch.recoverable) return;
  batch.failed = Math.max(0, batch.failed - batch.recoverable + (batch.paused || 0));
  batch.paused = batch.recoverable;
  for (const task of batch.tasks || []) {
    if (task.can_resume) Object.assign(task, { status: "paused", can_retry: false });
  }
}

async function pollOnce() {
  const { batches, feeds } = await api("/api/batches");
  batches.forEach(recovery);
  const present = new Set(batches.map(batch => batch.id));
  update(s => {
    s.batches = batches;
    s.feeds = feeds;
    let pruned = false;
    for (const id of [...s.snapshots.keys()]) {
      if (!present.has(id)) {
        s.snapshots.delete(id);
        pruned = true;
      }
    }
    for (const id of [...s.stale]) if (!present.has(id)) s.stale.delete(id);
    if (pruned) s.revision += 1;
    if (s.batchView.current && !present.has(s.batchView.current)) {
      s.batchView.current = "";
      s.batchView.selected.clear();
      s.batchView.expanded = "";
    }
    const kept = [...s.dismissed].filter(key => present.has(key.split("/")[0]));
    if (kept.length !== s.dismissed.size) {
      s.dismissed = new Set(kept);
      save("dismissed", kept);
    }
  });
  // Live batches refresh on every poll; finished ones load once through the background loader.
  const due = batches.filter(summary => (state.snapshots.has(summary.id) ? isStale(summary) : busyBatch(summary) || !summary.all_done));
  await Promise.all(due.map(summary => fetchBatch(summary.id)));
  loadHistory();
}

async function fetchBatch(id) {
  try {
    const snapshot = await api(`/api/batch/${encodeURIComponent(id)}`);
    if (!state.batches.some(batch => batch.id === id)) return;
    recovery(snapshot);
    update(s => {
      s.snapshots.set(id, snapshot);
      s.stale.delete(id);
      s.revision += 1;
    });
  } catch {
    // A pruned batch leaves with the next summary poll; anything else is retried then.
  }
}

// Fetch every stored batch once: live work first, then batches with failures, then newest first.
function loadHistory() {
  if (loader || state.connection !== "ready") return;
  const missing = state.batches.filter(batch => !state.snapshots.has(batch.id));
  if (!missing.length) {
    if (!state.historyReady) update(s => { s.historyReady = true; });
    return;
  }
  const rank = batch => (busyBatch(batch) ? 0 : batch.failed ? 1 : 2);
  const queue = missing.map((batch, index) => ({ batch, index }))
    .sort((a, b) => rank(a.batch) - rank(b.batch) || a.index - b.index)
    .map(item => item.batch.id);
  loader = Promise.all(Array.from({ length: Math.min(4, queue.length) }, async () => {
    while (queue.length) await fetchBatch(queue.shift());
  })).finally(() => {
    loader = null;
    if (!state.historyReady) update(s => { s.historyReady = true; });
  });
}

let derived = { batches: null, revision: -1, tasks: [] };

// Every loaded task, newest batch first, tagged with its batch for actions and grouping.
export function allTasks() {
  if (derived.batches === state.batches && derived.revision === state.revision) return derived.tasks;
  const tasks = [];
  for (const batch of state.batches) {
    const snapshot = state.snapshots.get(batch.id);
    for (const task of snapshot?.tasks || []) {
      tasks.push({ ...task, batch_id: batch.id, batch_created: batch.created_at || 0 });
    }
  }
  derived = { batches: state.batches, revision: state.revision, tasks };
  return tasks;
}

export async function moveTask(task, target, after) {
  if (state.busy || !target || !task.can_move || !target.can_move || task.status !== target.status) return;
  update(s => { s.busy = true; });
  try {
    await api(`/api/batch/${encodeURIComponent(task.batch_id)}/task/${encodeURIComponent(task.id)}/move`,
      { target: target.id, after });
  } finally {
    await poll;
    update(s => {
      s.busy = false;
      for (const batch of s.batches) if (batch.paused || batch.queued) s.stale.add(batch.id);
    });
    await refresh();
  }
}

export async function runAction(action, tasks) {
  if (action === "resume") tasks = [...tasks].sort((a, b) => a.queue_order - b.queue_order);
  await poll;
  update(s => { s.busy = true; });
  let succeeded = 0;
  const errors = [];
  try {
    // Bounded requests let a large selection report partial completion.
    for (let start = 0; start < tasks.length; start += ACTION_CHUNK) {
      const refs = tasks.slice(start, start + ACTION_CHUNK).map(task => ({ batch_id: task.batch_id, task_id: task.id }));
      const response = await api("/api/desktop/batch-action", { action, tasks: refs });
      succeeded += response.succeeded;
      errors.push(...response.errors);
    }
    return { succeeded, errors };
  } finally {
    await poll;
    update(s => {
      s.busy = false;
      for (const task of tasks) s.stale.add(task.batch_id);
    });
    await refresh();
  }
}

export function setDismissed(keys, dismissed) {
  update(s => {
    for (const key of keys) {
      if (dismissed) s.dismissed.add(key);
      else s.dismissed.delete(key);
    }
  });
  save("dismissed", [...state.dismissed]);
}

export async function saveSettings(patch) {
  const settings = await api("/api/desktop/settings", patch);
  update(s => applySettings(s, settings));
  return settings;
}

export async function setCookies(platform, path) {
  const body = path === null ? { platform, path } : { platform, path, validate: true };
  const settings = await api("/api/desktop/cookies", body);
  if (settings.rejected) return settings.rejected;
  update(s => applySettings(s, settings));
}

export const library = change => api("/api/desktop/library", change);
export const subscriptions = change => api("/api/desktop/subscriptions", change);
export const checkSessions = body => api("/api/desktop/cookie-check", body);
export const checkUpdates = () => api("/api/desktop/updates", {});
export const runDiagnostics = task => api("/api/desktop/diagnostics",
  task ? { batch_id: task.batch_id, task_id: task.id } : {});

export const planOutput = options => api("/api/output-plan", options);

export function previewLinks(inputs, { media_type, audio_format, subtitle_options, output_options }, reuse) {
  const body = { inputs };
  if (media_type === "audio") Object.assign(body, { media_type, audio_format });
  if (media_type === "subtitle") body.media_type = media_type;
  if (subtitle_options && Object.values(subtitle_options).some(Boolean)) body.subtitle_options = subtitle_options;
  if (output_options) body.output_options = output_options;
  if (reuse) body.reuse_preview_id = reuse;
  return api("/api/preview", body);
}

async function adopt(response) {
  await poll;
  update(s => { s.fresh = response.batch_id; });
  await refresh();
}

export async function startDownload(options, previewId, entryIds) {
  const response = await api("/api/download", { ...options, preview_id: previewId, selected_entry_ids: entryIds });
  await adopt(response);
  return response;
}

export const inspectMedia = (path, at, stamp) => api("/api/desktop/media", { path, at, stamp });

export async function startExtraction(body) {
  const response = await api("/api/desktop/extract", body);
  await adopt(response);
  return response;
}

export const pickPath = (kind, initialDir) => invoke("pick_path", initialDir ? { kind, initialDir } : { kind });
export const reveal = path => invoke("reveal_path", { path });
export const openLink = url => invoke("open_link", { url });

// The folder new work saves to unless the composer overrides it.
export function defaultFolder() {
  return state.settings?.download_dir || state.settings?.default_download_dir || state.capabilities?.default_download_dir || "";
}
