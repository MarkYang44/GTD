// A draft remains separate from the composer until Apply. Only an explicit
// inspection may contact the source. Subsequent changes re-plan cached metadata.
import { checkCookies } from "./cookie-check.js";
import { codecs, describeVariant, limits } from "./output-values.js";
import { defaultFolder, pickPath, planOutput, previewLinks, saveSettings } from "./service.js";
import { state, t } from "./store.js";
import { errorParts } from "./strings.js";
import { $, closeDialog, element, openDialog, setText } from "./ui.js";

const dialog = $("output-dialog");
const template = $("output-template");
const preset = $("output-preset");
const source = $("output-source");
const format = $("output-format");
const isVideo = () => format.value === "video";
const isSrt = () => format.value === "subtitle";
const sections = window.GtdSections($("output-section"), (zh, en) => state.language === "zh" ? zh : en, () => {
  syncTurbo();
  queuePlan(100);
});
const presets = () => state.settings?.presets || [];
const tracks = ["subtitles", "automatic", "danmaku"];
let session = null;

function report(node, message, error = false) {
  setText(node, message || "");
  node.hidden = !message;
  node.dataset.error = String(error);
}

function choices(control, values, selected) {
  control.replaceChildren(...values.map(([key, label]) => new Option(label, key)));
  control.value = selected;
}

function draft() {
  const output = sections.read(isSrt());
  if (isVideo()) {
    if ($("output-quality").value !== "best") output.quality = $("output-quality").value;
    if ($("output-codec").value !== "auto") output.codec = $("output-codec").value;
  }
  if (template.value.trim()) output.template = template.value.trim();
  return {
    media_type: isSrt() ? "subtitle" : isVideo() ? "video" : "audio",
    audio_format: isVideo() || isSrt() ? "mp3" : format.value,
    subtitle_options: isVideo() ? Object.fromEntries(tracks.map(key => [key, $("output-" + key).checked])) : {},
    speed_mode: !isSrt() && !sections.clipping && $("output-turbo").checked ? "turbo" : "standard",
    download_dir: session.folder,
    output_options: output,
  };
}

function updateActions() {
  const { valid, saving, inspecting } = session;
  $("output-apply").disabled = !valid || saving || inspecting;
  $("preset-save").disabled = !valid || saving || !$("preset-name").value.trim();
  $("output-inspect").disabled = !session.inputs.length || inspecting || saving;
  for (const id of ["output-cancel", "output-close", "output-reset", "preset-delete", "preset-cancel"]) {
    $(id).disabled = saving;
  }
}

function setFolder(path) {
  session.folder = path;
  setText($("output-folder"), path || defaultFolder());
  $("output-default").hidden = !path;
}

function showFormats(plan) {
  const estimate = $("output-estimate");
  const formatList = $("output-variants");
  const show = isVideo() && !plan.sample;
  formatList.hidden = !show || !plan.variants.length;
  estimate.hidden = !show;
  if (!show) return;
  estimate.dataset.warning = String(plan.unavailable || plan.codec_fallback);
  const message = plan.error_code ? errorParts({ error_code: plan.error_code, message: plan.reason }, state.language).message : plan.unavailable ? t("limitUnavailable") : !plan.variant ? t("formatPending")
    : [t("chosenFormat"), describeVariant(plan.variant, t), plan.codec_fallback && t("codecFallback")].filter(Boolean).join(" · ");
  setText(estimate, message);
  const list = $("output-rows");
  const focus = list.contains(document.activeElement) && document.activeElement.dataset.format;
  list.replaceChildren(...plan.variants.map(row => {
    const selectable = limits.includes(row.quality) && Object.hasOwn(codecs, row.codec);
    const item = element(selectable ? "button" : "div", "output-variant", describeVariant(row, t));
    if (selectable) {
      item.type = "button";
      item.dataset.format = row.quality + "-" + row.codec;
      item.onclick = () => {
        $("output-quality").value = row.quality;
        $("output-codec").value = row.codec;
        queuePlan();
      };
    }
    if (row.quality === plan.variant?.quality && row.codec === plan.variant?.codec) {
      item.dataset.active = "true";
      item.prepend("✓ ");
    }
    if (selectable) item.setAttribute("aria-pressed", String(!!item.dataset.active));
    return item;
  }));
  if (focus) Array.from(list.children).find(item => item.dataset.format === focus)?.focus({ preventScroll: true });
}

function queuePlan(delay = 0) {
  const current = session;
  const seq = ++current.sequence;
  clearTimeout(current.timer);
  current.valid = false;
  updateActions();
  current.timer = setTimeout(async () => {
    const data = draft();
    const missingEnd = sections.clipping && !data.output_options.end;
    if (missingEnd) {
      delete data.output_options.start;
      delete data.output_options.end;
    }
    if (current.preview && source.value) {
      data.preview_id = current.preview.preview_id;
      data.entry_id = source.value;
    }
    try {
      const plan = await planOutput(data);
      if (current !== session || seq !== current.sequence) return;
      sections.show(isSrt(), plan);
      const error = plan.error_code && current.preview?.entries.length === 1
        ? errorParts({ error_code: plan.error_code, message: plan.reason }, state.language).message : "";
      current.valid = !missingEnd && !error;
      report($("output-error"), missingEnd ? t("clipEnd") : error, !current.valid);
      template.removeAttribute("aria-invalid");
      showFormats(plan);
      report($("template-example"), t(plan.sample ? "templateSample" : "templatePreview") + " · " + plan.filename);
    } catch (error) {
      if (current !== session || seq !== current.sequence) return;
      const parts = errorParts(error, state.language);
      if (parts.code === "PREVIEW_EXPIRED") {
        setSources(null);
        report($("output-inspect-status"), parts.message, true);
        queuePlan();
        return;
      }
      if (parts.code === "INVALID_REQUEST" && !sections.clipping) template.setAttribute("aria-invalid", "true");
      report($("output-error"), parts.message, true);
      $("template-example").hidden = $("output-estimate").hidden = $("output-variants").hidden = true;
    }
    updateActions();
  }, delay);
}

function setSources(result) {
  // An active duplicate still has readable formats. A failed input does not.
  const entries = result?.entries.filter(e => e.error_code === "SUBTITLE_UNAVAILABLE" || (!e.error_code && (e.selectable || e.duplicate === "active"))) || [];
  session.preview = entries.length ? result : null;
  source.hidden = !entries.length;
  choices(source, entries.map(e => [e.id, e.position + ". " + e.title]), entries[0]?.id || "");
  source.title = source.selectedOptions[0]?.text || "";
  $("output-variants").open = false;
  queuePlan();
  return entries.length;
}

async function inspect() {
  const current = session;
  current.inspecting = true;
  updateActions();
  const status = $("output-inspect-status");
  report(status, t("previewBusy"));
  try {
    if (!await checkCookies({ inputs: current.inputs }) || current !== session) {
      if (current === session) report(status, "");
      return;
    }
    const captions = isSrt();
    const result = await previewLinks(current.inputs, { media_type: captions ? "subtitle" : "video" });
    result.captions = captions;
    if (current !== session) return;
    const count = setSources(result);
    const first = result.entries.find(e => e.error_code);
    const error = first && errorParts({ error_code: first.error_code, message: first.unavailable_reason }, state.language).message;
    report(status, !count ? error || t("noEntries") : count < result.entries.length ? t("inspectPartial") : "", !count);
  } catch (error) {
    if (current === session) report(status, errorParts(error, state.language).message, true);
  } finally {
    if (current === session) {
      current.inspecting = false;
      updateActions();
    }
  }
}

function syncTurbo() {
  $("output-turbo").parentElement.hidden = isSrt() || sections.clipping;
}

function syncFields() {
  const video = isVideo();
  sections.show(isSrt());
  syncTurbo();
  if (isSrt() && session.preview && !session.preview.captions) {
    setSources(null);
    report($("output-inspect-status"), t("inspectAgain"));
  }
  for (const id of ["quality-field", "codec-field", "output-tracks"]) $(id).hidden = !video;
  setText($("output-inspect"), t(isSrt() ? "inspectSubs" : video ? "inspectFormats" : "inspectAudio"));
  setText($("output-hint"), t(isSrt() ? "srtHint" : video ? "outputHint" : "formatHint_" + format.value));
  setText($("output-more-label"), t(isSrt() ? "outputFolder" : video ? "extraVideo" : "extraAudio"));
  $("output-automatic").disabled = !$("output-subtitles").checked;
  if ($("output-automatic").disabled) $("output-automatic").checked = false;
  const fields = {
    title: "templateTitle", uploader: "templateUploader", index: "templateIndex", platform: "templatePlatform",
    date: "templateDate",
    ...(!isSrt() && { quality: video ? "templateQuality" : "templateAudio", codec: "templateCodec" }),
    id: null,
  };
  $("output-tokens").replaceChildren(...Object.entries(fields).map(([key, name]) => {
    const token = "{" + key + "}";
    const button = element("button", "", name ? t(name) : "ID");
    button.type = "button";
    button.title = token;
    button.dataset.token = key;
    button.onclick = () => {
      if (template.value.length - (template.selectionEnd - template.selectionStart) + token.length > template.maxLength) {
        report($("output-error"), t("templateLimit"), true);
        template.focus();
        return;
      }
      template.setRangeText(token, template.selectionStart, template.selectionEnd, "end");
      template.focus();
      queuePlan();
    };
    return button;
  }));
  queuePlan();
}

function fill(data) {
  format.value = data.media_type === "audio" ? data.audio_format : data.media_type || "video";
  sections.fill(data.output_options);
  $("output-quality").value = data.output_options?.quality || "best";
  $("output-codec").value = data.output_options?.codec || "auto";
  template.value = data.output_options?.template || "";
  for (const key of tracks) $("output-" + key).checked = !!data.subtitle_options?.[key];
  $("output-turbo").checked = data.speed_mode === "turbo" && !$("output-turbo").disabled;
  setFolder(data.download_dir || "");
  syncFields();
}

function closeEditor() {
  session.editing = null;
  $("preset-editor").hidden = true;
  $("preset-edit").hidden = !preset.value;
  $("preset-new").hidden = false;
  report($("preset-status"), "");
}

function showPresets(selected = "") {
  choices(preset, [["", t("currentOptions")], ...presets().map(p => [p.name, p.name])], selected);
  preset.title = preset.value;
  closeEditor();
}

function editPreset(name) {
  session.editing = name;
  $("preset-editor").hidden = false;
  $("preset-new").hidden = $("preset-edit").hidden = true;
  $("preset-name").value = name;
  $("preset-delete").hidden = !name;
  setText($("preset-delete"), t("remove"));
  report($("preset-status"), name ? t("editPresetHint") : "");
  updateActions();
  $("preset-name").focus();
  $("preset-name").select();
}

async function savePreset(remove = false) {
  if (session.saving) return;
  const name = $("preset-name").value.trim().normalize("NFC");
  const items = [...presets()];
  const index = items.findIndex(p => p.name === session.editing);
  if (remove) {
    if (index < 0) return;
    if ($("preset-delete").textContent !== t("confirmPresetDelete")) {
      setText($("preset-delete"), t("confirmPresetDelete"));
      return;
    }
    items.splice(index, 1);
  } else {
    if (!name || items.some((p, i) => i !== index && p.name.toLowerCase() === name.toLowerCase())) {
      report($("preset-status"), t("presetConflict"), true);
      $("preset-name").focus();
      return;
    }
    items[index < 0 ? items.length : index] = { name, ...draft() };
  }
  session.saving = true;
  updateActions();
  dialog.querySelector(".output-body").inert = true;
  try {
    await saveSettings({ presets: items });
    showPresets(remove ? "" : name);
    report($("preset-status"), t(remove ? "presetRemoved" : "presetSaved"));
  } catch (error) {
    report($("preset-status"), errorParts(error, state.language).message, true);
  } finally {
    dialog.querySelector(".output-body").inert = false;
    session.saving = false;
    updateActions();
    (session.editing === null ? preset : $("preset-name")).focus();
  }
}

function close() {
  if (!session || session.saving) return;
  clearTimeout(session.timer);
  session = null;
  closeDialog(dialog, { returnFocus: $("composer-output") });
}

export function openOutput(initial, inputs, onApply, previous) {
  session = { initial, inputs, onApply, sequence: 0, valid: false, saving: false, inspecting: false };
  const entries = ["mp3", "source", "flac", "wav"].map(f => [f, t("formatLabel_" + f)]);
  choices(format, [["video", t("video")], ...entries, ["subtitle", t("srtMode")]], "video");
  const qualityLabels = { "2160p": "4K · 2160p", "4320p": "8K · 4320p" };
  choices($("output-quality"), [["best", t("bestQuality")], ...limits.map(q => [q, qualityLabels[q] || q])], "best");
  choices($("output-codec"), [["auto", t("autoCodec")], ...Object.entries(codecs)], "auto");
  $("output-turbo").disabled = !state.capabilities?.aria2c_available;
  $("output-more").open = false;
  report($("output-error"), "");
  report($("output-inspect-status"), inputs.length ? "" : t("inspectHelp"));
  $("template-example").hidden = $("output-estimate").hidden = $("output-variants").hidden = true;
  showPresets();
  fill(initial);
  setSources(isSrt() && !previous?.captions ? null : previous);
  openDialog(dialog);
  dialog.querySelector(".output-body").scrollTop = 0;
  $("output-title").focus({ preventScroll: true });
}

dialog.oncancel = event => { event.preventDefault(); close(); };
$("output-cancel").onclick = $("output-close").onclick = close;
$("output-apply").onclick = () => {
  session.onApply(draft(), session.preview);
  close();
};
$("output-reset").onclick = () => {
  showPresets();
  fill({});
  preset.focus();
};
$("output-inspect").onclick = inspect;
$("output-default").onclick = () => setFolder("");
$("output-choose").onclick = async () => {
  const current = session;
  try {
    const folder = await pickPath("folder", current.folder || defaultFolder());
    if (folder && current === session) setFolder(folder);
  } catch (error) {
    if (current === session) report($("output-error"), errorParts(error, state.language).message, true);
  }
};
preset.onchange = () => {
  closeEditor();
  preset.title = preset.value;
  fill(presets().find(p => p.name === preset.value) || session.initial);
};
$("preset-new").onclick = () => editPreset("");
$("preset-edit").onclick = () => editPreset(preset.value);
$("preset-cancel").onclick = () => { closeEditor(); preset.focus(); };
$("preset-save").onclick = () => savePreset();
$("preset-delete").onclick = () => savePreset(true);
$("preset-name").oninput = () => {
  setText($("preset-delete"), t("remove"));
  updateActions();
};
$("preset-name").onkeydown = event => {
  if (event.key === "Enter" && !event.isComposing && !$("preset-save").disabled) {
    event.preventDefault();
    savePreset();
  }
};
source.onchange = () => {
  source.title = source.selectedOptions[0]?.text || "";
  queuePlan();
};
format.onchange = syncFields;
$("output-quality").onchange = $("output-codec").onchange = () => queuePlan();
$("output-subtitles").onchange = syncFields;
$("output-automatic").onchange = $("output-danmaku").onchange = () => queuePlan();
template.oninput = () => queuePlan(120);
