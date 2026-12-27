// Diagnostics never call GitHub. Only an explicit update check leaves the machine.
import { $, element, button, callout, copyText, openDialog, closeDialog } from "./ui.js";
import { checkUpdates, runDiagnostics, openLink } from "./service.js";
import { state, t } from "./store.js";
import { platformName } from "./tasks.js";

const dialog = $("support");
const body = $("support-body");
const status = $("support-status");
const copy = $("copy-report");
const retry = $("support-retry");
let current = null;

function guidance(code) {
  switch (code) {
    case "MEDIA_FORBIDDEN": return "diagnostic403";
    case "NETWORK_TIMEOUT": case "NETWORK_CONNECTION_RESET": return "diagnosticNetwork";
    case "RATE_LIMITED": return "diagnosticRate";
    case "MEMBERSHIP_REQUIRED": case "AUTH_REQUIRED": return "diagnosticAuth";
    case "GEO_RESTRICTED": return "diagnosticRegion";
    case "SOURCE_UNAVAILABLE": return "diagnosticSourceUnavailable";
    case "STORAGE_ERROR": return "diagnosticFolder";
    case "ARIA2_FAILED": return "diagnosticTurbo";
    default: return "diagnosticGeneric";
  }
}

function showReport(session, data) {
  const { task, folder, tools } = data;
  const issues = new Set();
  if (folder.status === "blocked") issues.add("diagnosticFolder");
  if (folder.free_mib != null && folder.free_mib < 1024) issues.add("diagnosticSpace");
  if (!data.ejs || Object.values(tools).some(value => !value)) issues.add("diagnosticRepair");
  const warnings = issues.size > 0;
  if (task) issues.add(guidance(task.error_code));
  const messages = [...issues].map(key => t(key));
  const title = warnings ? messages.shift() : t(task ? "diagnosticTask" : "diagnosticOk");
  body.append(callout({
    tone: warnings ? "warning" : task ? "info" : "ok", message: title, suggestion: messages.join("\n"),
  }));

  // The entire copied report is visible here. Never serialize a task, API error or settings.
  const list = element("dl", "report-list");
  const lines = [];
  function row(label, value, warn = false) {
    const line = element("div", "report-row");
    const detail = value || t("toolMissing");
    line.append(element("dt", "", label), element("dd", warn || !value ? "report-warning" : "", detail));
    list.append(line);
    lines.push(label + "\t" + detail);
  }
  if (task) {
    row(t("diagnosticSource"), platformName(task.platform, t) + " · " + t(task.media_type));
    row(t("errorCode"), task.error_code);
    row(t("attempts"), String(task.attempts));
  }
  const os = data.system === "Darwin" ? "macOS" : data.system;
  row(t("systemInfo"), [os, data.release, data.machine].join(" "));
  row("GTD Desktop", data.current || state.version);
  row("Python", data.python);
  row("yt-dlp", data.engine);
  row("yt-dlp-ejs", data.ejs);
  row("FFmpeg", tools.ffmpeg);
  row("ffprobe", tools.ffprobe);
  row("Node.js", tools.node);
  row("aria2c", tools.aria2c);
  row(t(task ? "taskFolder" : "defaultFolder"), t("folder_" + folder.status), folder.status === "blocked");
  if (folder.free_mib != null) {
    const size = folder.free_mib < 1024 ? folder.free_mib + " MiB" : (folder.free_mib / 1024).toFixed(1) + " GiB";
    row(t("freeSpace"), size, folder.free_mib < 1024);
  }
  body.append(list);
  session.report = lines.join("\n");
  copy.hidden = false;
}

function showUpdates(session, data) {
  for (const [name, item, repo] of [
    ["GTD", data.app, "MarkYang44/GTD"], ["yt-dlp", data.engine, "yt-dlp/yt-dlp"],
  ]) {
    const available = item.status === "available";
    const tone = available ? "info" : item.status === "current" ? "ok" : "warning";
    const actions = [];
    // Construct the target from a fixed repository and a validated numeric tag, never an API-provided URL.
    if (available && /^v?\d{1,6}(?:\.\d{1,6}){2,3}$/.test(item.latest)) {
      actions.push(button(t("openRelease", { name }), async () => {
        try {
          await openLink("https://github.com/" + repo + "/releases/tag/" + item.latest);
        } catch {
          if (session === current) status.textContent = t("releaseFailed");
        }
      }, "secondary compact", "external"));
    }
    const version = item.current || t("unknown");
    body.append(callout({
      tone, message: name + " " + version + (available ? " → " + item.latest : ""),
      suggestion: t("update_" + item.status), actions,
    }));
  }
  body.append(element("p", "dialog-meta", t("updateEngine")));
}

async function run(session) {
  retry.disabled = true;
  session.report = "";
  copy.hidden = true;
  body.replaceChildren(element("p", "dialog-meta", t(session.updates ? "updatesBusy" : "diagnosticBusy")));
  body.setAttribute("aria-busy", "true");
  status.textContent = "";
  try {
    const data = await (session.updates ? checkUpdates() : runDiagnostics(session.task));
    if (current !== session) return;
    body.replaceChildren();
    if (session.updates) showUpdates(session, data);
    else showReport(session, data);
    status.textContent = t("checkedAt", { time: new Date().toLocaleTimeString(state.language === "zh" ? "zh-CN" : "en-US") });
  } catch {
    if (current !== session) return;
    body.replaceChildren(callout({ message: t("supportFailed") }));
    status.textContent = "";
  } finally {
    if (current === session) {
      body.setAttribute("aria-busy", "false");
      body.scrollTop = 0;
      retry.disabled = false;
    }
  }
}

function show(updates, task) {
  current = { updates, task, returnFocus: document.activeElement };
  $("support-title").textContent = t(updates ? "checkUpdates" : "diagnostics");
  $("support-intro").textContent = t(updates ? "updatesIntro" : "diagnosticIntro");
  void run(current);
  openDialog(dialog);
  $("support-title").focus();
}

function close() {
  const target = current?.returnFocus;
  current = null;
  closeDialog(dialog, { returnFocus: target });
}

export const diagnose = task => show(false, task);

export function initSupport() {
  $("check-updates").addEventListener("click", () => show(true));
  $("run-diagnostics").addEventListener("click", () => diagnose());
  $("close-support").addEventListener("click", close);
  dialog.addEventListener("cancel", event => { event.preventDefault(); close(); });
  retry.addEventListener("click", () => { if (current) void run(current); });
  copy.addEventListener("click", async () => {
    const session = current;
    if (!session?.report) return;
    const ok = await copyText(session.report);
    if (session !== current) return;
    status.textContent = t(ok ? "reportCopied" : "copyFailed");
    if (!ok) window.getSelection()?.selectAllChildren(body.querySelector(".report-list"));
  });
}
