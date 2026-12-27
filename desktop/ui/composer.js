// The add bar at the top of Downloads: links (or one local video) plus the options that apply to them.
// Options persist between launches; a one-off folder choice lasts until the app restarts.
import { checkCookies } from "./cookie-check.js";
import { openOutput } from "./output.js";
import { codecs, limits, outputSummary } from "./output-values.js";
import { errorParts, formatError } from "./strings.js";
import { $, fillCallout, isMac, setText, toast } from "./ui.js";
import { toggleMenu } from "./menu.js";
import { load, save } from "./prefs.js";
import { MAX_SELECTED, openCollection } from "./collection.js";
import { defaultFolder, inspectMedia, pickPath, previewLinks, reveal, startDownload, startExtraction } from "./service.js";
import { flush, state, t, update } from "./store.js";

export const MAX_LINKS = 20;
const AUDIO_FORMATS = ["mp3", "flac", "source", "wav"];
const EXTRACT_FORMATS = ["source", "mp3"];
const saved = load("composer", {});
const options = {
  media: ["audio", "subtitle"].includes(saved.media) ? saved.media : "video",
  language: typeof saved.language === "string" ? saved.language : "",
  secondary: typeof saved.secondary === "string" ? saved.secondary : "",
  audioFormat: AUDIO_FORMATS.includes(saved.audioFormat) ? saved.audioFormat : "mp3",
  extractFormat: EXTRACT_FORMATS.includes(saved.extractFormat) ? saved.extractFormat : "source",
  subtitles: saved.subtitles === true,
  automatic: saved.subtitles === true && saved.automatic === true,
  danmaku: saved.danmaku === true,
  turbo: saved.turbo === true,
  quality: limits.includes(saved.quality) ? saved.quality : "",
  codec: Object.hasOwn(codecs, saved.codec) ? saved.codec : "",
  organize: ["platform", "author", "collection"].includes(saved.organize) ? saved.organize : "",
  template: typeof saved.template === "string" ? saved.template : "",
};
let inspection = null;
let clip = null;
const local = { file: "", folder: "", busy: false, checking: false, error: null };
const field = $("composer-links");

function setOption(name, value) {
  options[name] = value;
  if (name === "subtitles" && !value) options.automatic = false;
  save("composer", options);
  render();
}

const readLinks = () => field.value.split(/\r?\n/).map(line => line.trim()).filter(Boolean);
const turboReady = () => Boolean(state.capabilities?.aria2c_available) && state.connection === "ready";
const folder = () => local.folder || defaultFolder();
const basename = path => path.split(/[\\/]/).filter(Boolean).pop() || path;

function showError(parts) {
  local.error = typeof parts === "string" ? { message: parts } : parts;
  render();
}

function clearError() {
  if (!local.error) return;
  local.error = null;
  render();
}

function autogrow() {
  field.style.height = "auto";
  field.style.height = `${Math.min(field.scrollHeight, 168)}px`;
}

function collectOptions() {
  const request = {
    media_type: options.media,
    audio_format: options.media === "audio" ? options.audioFormat : "mp3",
    speed_mode: !clip && options.media !== "subtitle" && turboReady() && options.turbo ? "turbo" : "standard",
    download_dir: local.folder || state.settings?.download_dir || "",
  };
  if (options.media === "video") {
    request.subtitle_options = { subtitles: options.subtitles, automatic: options.subtitles && options.automatic, danmaku: options.danmaku };
  }
  const output = { ...clip };
  if (options.media === "subtitle" && options.language) {
    output.language = options.language;
    if (options.secondary) output.secondary = options.secondary;
  }
  if (options.media === "video" && options.quality) output.quality = options.quality;
  if (options.media === "video" && options.codec) output.codec = options.codec;
  if (options.organize) output.organize = options.organize;
  if (options.template) output.template = options.template;
  if (Object.keys(output).length) request.output_options = output;
  return request;
}

function editOutput() {
  const inputs = readLinks();
  const initial = { ...collectOptions(), download_dir: local.folder };
  // A custom folder, like the normal picker, lasts for this session.
  openOutput(initial, inputs.length <= MAX_LINKS ? inputs : [], (data, preview) => {
    const profile = data.output_options;
    options.media = data.media_type;
    if (data.media_type === "video") {
      options.quality = profile.quality || "";
      options.codec = profile.codec || "";
      for (const key of ["subtitles", "automatic", "danmaku"]) options[key] = !!data.subtitle_options[key];
    } else if (data.media_type === "subtitle") {
      options.language = profile.language || "";
      options.secondary = profile.secondary || "";
    } else {
      options.audioFormat = data.audio_format;
    }
    options.template = profile.template || "";
    options.organize = profile.organize || "";
    clip = profile.end ? { start: profile.start, end: profile.end } : null;
    if (!clip && options.media !== "subtitle") options.turbo = data.speed_mode === "turbo";
    save("composer", options);
    inspection = preview && { source: field.value, result: preview };
    useFolder(data.download_dir || defaultFolder());
  }, inspection?.source === field.value ? inspection.result : null);
}

// New tasks should be visible right away: leave scopes that would filter them out.
function afterAdd(response, source, retryIndices = []) {
  inspection = null;
  let retained = 0;
  if (source != null && field.value === source) {
    const retry = readLinks().filter((_, i) => retryIndices.includes(i + 1));
    field.value = retry.join("\n");
    retained = retry.length;
    if (!retained) clip = null;
    autogrow();
  }
  update(s => {
    if (!["all", "active", "queued"].includes(s.downloads.scope)) s.downloads.scope = "all";
  });
  const message = t("added", { count: response.task_count }) + (retained ? " " + t("linksRetained", { count: retained }) : "");
  toast(message, { dismissLabel: t("dismiss") });
  render();
}

async function submit() {
  if (local.busy || state.connection !== "ready") return;
  if (local.file) {
    await extractFile();
    return;
  }
  const inputs = readLinks();
  if (!inputs.length) {
    field.focus();
    return;
  }
  if (inputs.length > MAX_LINKS) {
    showError(t("linkLimit"));
    field.focus();
    return;
  }
  local.error = null;
  local.busy = true;
  local.checking = true;
  render();
  const source = field.value;
  const request = collectOptions();
  try {
    if (!await checkCookies({ inputs })) return;
    local.checking = false;
    render();
    const reuse = inspection?.source === source && !inspection.result.entries.some(e => e.error_code)
      ? inspection.result.preview_id : undefined;
    const result = await previewLinks(inputs, request, reuse);
    const selectable = result.entries.filter(entry => entry.selectable).slice(0, MAX_SELECTED).map(entry => entry.id);
    if (result.requires_selection) {
      openCollection({ result, options: request, returnFocus: field,
        onAdded: response => afterAdd(response, source, result.retry_input_indices) });
    } else if (selectable.length) {
      afterAdd(await startDownload(request, result.preview_id, selectable), source);
    } else {
      local.error = { message: t("noEntries") };
    }
  } catch (error) {
    local.error = errorParts(error, state.language);
  } finally {
    local.checking = false;
    local.busy = false;
    render();
  }
}

async function extractFile() {
  local.error = null;
  local.busy = true;
  render();
  try {
    const response = await startExtraction({
      path: local.file, audio_format: options.extractFormat, download_dir: local.folder || state.settings?.download_dir || "",
    });
    local.file = "";
    afterAdd(response, null);
    flush();
    field.focus();
  } catch (error) {
    local.error = errorParts(error, state.language);
  } finally {
    local.busy = false;
    render();
  }
}

export function mediaTools(path = local.file, fromLibrary = false) {
  if (local.busy || !path) return;
  local.error = null;
  window.gtdMediaTools({
    name: basename(path), destination: folder(), audioFormat: options.extractFormat,
    tr: (zh, en) => state.language === "zh" ? zh : en,
    inspect: (at, info) => inspectMedia(path, at, info?.stamp),
    errorText: error => formatError(error, state.language),
    pickFolder: current => pickPath("folder", current),
    submit: async (data, info, download_dir) => {
      const response = await startExtraction({ path, stamp: info.stamp, download_dir, ...data });
      if (!fromLibrary) local.file = "";
      update(s => {
        s.view = "downloads";
        s.downloads.scope = "all";
        s.downloads.query = "";
      });
      afterAdd(response, null);
      flush();
      requestAnimationFrame(() => {
        window.scrollTo({ top: 0 });
        focus();
      });
    },
  });
}

export async function pickFile() {
  if (local.busy) return;
  try {
    const path = await pickPath("video");
    if (!path) return;
    local.file = path;
    local.error = null;
    render();
    $("composer-submit").focus();
  } catch (error) {
    showError(errorParts(error, state.language));
  }
}

function folderKey(path) {
  // Windows accepts both separators, and drive and UNC paths ignore case.
  if (/^(?:[a-z]:[\\/]|\\\\)/i.test(path)) {
    return path.replace(/\\/g, "/").replace(/\/+$/, "").toLowerCase();
  }
  return path.replace(/\/+$/, "") || "/";
}

function useFolder(path) {
  local.folder = folderKey(path) === folderKey(defaultFolder()) ? "" : path;
  if (local.error?.code === "INVALID_DOWNLOAD_DIR") local.error = null;
  render();
}

function recentFolders(current) {
  // Batch summaries persist across launches and already arrive newest first.
  const seen = new Set([current, defaultFolder()].filter(Boolean).map(folderKey));
  const folders = [];
  for (const { download_dir: path } of state.batches) {
    if (typeof path !== "string" || !path.trim()) continue;
    const key = folderKey(path);
    if (seen.has(key)) continue;
    seen.add(key);
    folders.push(path);
    if (folders.length === 3) break;
  }
  return folders;
}

async function chooseFolder() {
  try {
    const location = await pickPath("folder", folder() || undefined);
    if (location) useFolder(location);
  } catch (error) {
    showError(errorParts(error, state.language));
  }
}

export function focus() {
  const target = local.file ? $("composer-submit") : field;
  target.focus({ preventScroll: false });
  if (target === field) field.setSelectionRange(field.value.length, field.value.length);
}

// Pasting outside a text field lands in the link box, on a line of its own.
export function prepareForPaste() {
  if (local.file) {
    local.file = "";
    render();
  }
  if (field.value && !field.value.endsWith("\n")) field.value += "\n";
  field.focus();
  field.setSelectionRange(field.value.length, field.value.length);
}

export function insertText(text) {
  const lines = String(text).split(/\r?\n/).map(line => line.trim()).filter(Boolean);
  if (!lines.length) return;
  local.file = "";
  const current = field.value.replace(/\s+$/, "");
  field.value = current ? `${current}\n${lines.join("\n")}` : lines.join("\n");
  local.error = null;
  autogrow();
  render();
  focus();
}

function formatMenu() {
  const extracting = Boolean(local.file);
  const formats = extracting ? EXTRACT_FORMATS : AUDIO_FORMATS;
  const key = extracting ? "extractFormat" : "audioFormat";
  return {
    label: t("audioFormat"),
    items: formats.map(format => ({
      type: "radio",
      label: t(`formatLabel_${format}`),
      hint: t(`${extracting ? "extractHint" : "formatHint"}_${format}`),
      checked: () => options[key] === format,
      run: () => setOption(key, format),
    })),
  };
}

function tracksMenu() {
  return {
    label: t("textTracks"),
    items: [
      { type: "checkbox", label: t("subtitles"), checked: () => options.subtitles, run: value => setOption("subtitles", value) },
      {
        type: "checkbox", label: t("automatic"), hint: t("automaticHint"),
        checked: () => options.automatic, disabled: () => !options.subtitles, run: value => setOption("automatic", value),
      },
      { type: "checkbox", label: t("danmaku"), hint: t("danmakuHint"), checked: () => options.danmaku, run: value => setOption("danmaku", value) },
      { type: "note", label: t("subtitlesHint") },
    ],
  };
}

function folderMenu() {
  const current = folder();
  const recent = recentFolders(current);
  return {
    label: t("outputFolder"),
    className: "folder-menu",
    items: [
      { type: "heading", label: current, mono: true, title: current },
      { label: t("chooseFolderEllipsis"), icon: "folder", run: chooseFolder },
      local.folder ? { label: t("useDefaultFolder"), hint: defaultFolder(), title: defaultFolder(), icon: "undo", run: () => useFolder(defaultFolder()) } : null,
      { label: t("openFolder"), icon: "external", disabled: !current, run: () => reveal(current).catch(error => showError(errorParts(error, state.language))) },
      recent.length ? { type: "separator" } : null,
      recent.length ? { type: "heading", label: t("recentFolders") } : null,
      ...recent.map(path => ({
        label: basename(path), hint: path, title: path, icon: "folder", run: () => useFolder(path),
      })),
    ],
  };
}

function trackSummary() {
  const parts = [];
  if (options.subtitles) parts.push(t(options.automatic ? "shortAutomatic" : "shortSubtitles"));
  if (options.danmaku) parts.push(t("shortDanmaku"));
  return parts.length ? parts.join(t("listSeparator")) : t("tracksOff");
}

export function render() {
  const ready = state.connection === "ready";
  const extracting = Boolean(local.file);
  const composer = $("composer");
  composer.dataset.mode = extracting ? "file" : "links";
  composer.dataset.busy = String(local.busy);
  composer.dataset.media = options.media;
  field.hidden = extracting;
  $("composer-file").hidden = !extracting;
  if (extracting) {
    setText($("composer-file-name"), basename(local.file));
    setText($("composer-file-path"), local.file);
    $("composer-file-path").title = local.file;
  }
  field.readOnly = local.busy;
  const count = readLinks().length;
  const counter = $("composer-count");
  counter.hidden = extracting || count === 0;
  setText(counter, count > MAX_LINKS ? t("linkCountOver", { count, max: MAX_LINKS }) : t("linkCount", { count }));
  counter.dataset.invalid = String(count > MAX_LINKS);

  for (const input of document.querySelectorAll('input[name="composer-media"]')) {
    input.checked = input.value === options.media;
    input.disabled = local.busy;
  }
  $("composer-media").hidden = extracting;
  $("composer-tools").hidden = !extracting;
  $("composer-tools").disabled = local.busy || !ready;
  const output = $("composer-output");
  output.hidden = extracting;
  output.disabled = local.busy || !ready;
  const captions = options.media === "subtitle";
  const languages = [options.language || t("autoLanguage"), options.secondary].filter(Boolean).join(" + ");
  const summary = captions ? t("srtSummary", { languages })
    : options.media === "audio" ? t("clipsPresets")
    : options.quality || options.codec ? outputSummary(options, t) : t("qualityClips");
  setText(output.querySelector(".property-value"), summary);
  output.title = [t("outputTip"), summary, options.template].filter(Boolean).join(" · ");
  output.setAttribute("aria-label", t("outputOptions") + " · " + output.title);
  output.dataset.custom = String(Boolean(collectOptions().output_options));
  const format = $("composer-format");
  format.hidden = !extracting && options.media !== "audio";
  const formatValue = t(`formatLabel_${extracting ? options.extractFormat : options.audioFormat}`);
  setText(format.querySelector(".property-value"), formatValue);
  format.setAttribute("aria-label", `${t("audioFormat")}: ${formatValue}`);
  format.disabled = local.busy;
  const tracks = $("composer-tracks");
  tracks.hidden = extracting || options.media !== "video";
  const trackValue = trackSummary();
  setText(tracks.querySelector(".property-value"), trackValue);
  tracks.setAttribute("aria-label", `${t("textTracks")}: ${trackValue}`);
  tracks.dataset.on = String(options.subtitles || options.danmaku);
  tracks.disabled = local.busy;
  const turbo = $("composer-turbo");
  turbo.hidden = extracting || captions;
  turbo.disabled = local.busy || !!clip || !turboReady();
  turbo.setAttribute("aria-pressed", String(!clip && turboReady() && options.turbo));
  turbo.title = t(clip ? "clipTurbo" : state.connection === "unavailable" ? "turboOffline" : !state.capabilities ? "turboChecking"
    : state.capabilities.aria2c_available ? "turboReady" : "turboMissing");
  const place = $("composer-folder");
  const current = folder();
  setText(place.querySelector(".property-value"), current ? basename(current) : t("outputFolder"));
  place.title = current;
  place.setAttribute("aria-label", `${t("outputFolder")}: ${current}`);
  place.dataset.custom = String(Boolean(local.folder));
  place.disabled = local.busy;
  $("composer-from-file").hidden = extracting;
  $("composer-from-file").disabled = local.busy;
  $("composer-file-clear").disabled = local.busy;

  const submitButton = $("composer-submit");
  submitButton.disabled = local.busy || !ready || (!extracting && (count === 0 || count > MAX_LINKS));
  const busyLabel = local.checking ? "sessionChecking" : extracting ? "preparing" : "previewBusy";
  setText(submitButton.querySelector(".button-label"), t(local.busy ? busyLabel : extracting ? "startExtract" : "downloadAction"));
  submitButton.dataset.busy = String(local.busy);

  const hint = !ready ? t(state.connection === "unavailable" ? "turboOffline" : "starting")
    : extracting ? t(`extractHint_${options.extractFormat}`)
      : options.media === "audio" ? t(`formatHint_${options.audioFormat}`)
        : t("composerKeys", { enter: isMac ? "↩" : "Enter", newline: isMac ? "⇧↩" : "Shift+Enter" });
  const clipped = !extracting && clip;
  $("clear-clip").hidden = !clipped;
  $("clear-clip").disabled = local.busy;
  setText($("composer-hint"), clipped ? t("clip") + " · " + clip.start + " – " + clip.end
    : captions && !extracting && ready ? t("srtHint") : hint);

  const notice = $("composer-notice");
  notice.hidden = !local.error;
  if (local.error) fillCallout(notice, { tone: "error", codeLabel: t("errorCode"), ...local.error });
}

function onMenu(anchor, build) {
  if (!anchor.disabled) toggleMenu(anchor, build);
}

$("composer").addEventListener("submit", event => {
  event.preventDefault();
  submit();
});
field.addEventListener("input", () => {
  inspection = null;
  autogrow();
  if (local.error && readLinks().length <= MAX_LINKS) local.error = null;
  if (readLinks().length > MAX_LINKS) local.error = { message: t("linkLimit") };
  render();
});
field.addEventListener("keydown", event => {
  if (event.key !== "Enter" || event.isComposing || event.keyCode === 229) return;
  const modifier = event.metaKey || event.ctrlKey;
  if (event.shiftKey && !modifier) return;
  event.preventDefault();
  if (!$("composer-submit").disabled) submit();
});
for (const input of document.querySelectorAll('input[name="composer-media"]')) {
  input.addEventListener("change", () => setOption("media", input.value));
}
$("clear-clip").onclick = () => { clip = null; render(); $("composer-output").focus(); };
$("composer-output").addEventListener("click", editOutput);
$("composer-tools").onclick = event => {
  // WebKit doesn't focus buttons on pointer clicks. Remember where Escape should return.
  event.currentTarget.focus({ preventScroll: true });
  mediaTools();
};
$("composer-format").addEventListener("click", event => onMenu(event.currentTarget, formatMenu));
$("composer-tracks").addEventListener("click", event => onMenu(event.currentTarget, tracksMenu));
$("composer-folder").addEventListener("click", event => onMenu(event.currentTarget, folderMenu));
$("composer-turbo").addEventListener("click", () => setOption("turbo", !(turboReady() && options.turbo)));
$("composer-from-file").addEventListener("click", pickFile);
$("composer-file-clear").addEventListener("click", () => {
  local.file = "";
  local.error = null;
  render();
  field.focus();
});
