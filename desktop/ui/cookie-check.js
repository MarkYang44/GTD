// Keep the original composer/selection intact while the user decides what to do.
import { checkSessions, pickPath, setCookies } from "./service.js";
import { state, t } from "./store.js";
import { formatError } from "./strings.js";
import { platformName } from "./tasks.js";
import { $, button, element, openDialog, toast } from "./ui.js";

let pending = false;
const guest = new Set();

export async function checkCookies(request) {
  if (pending) {
    toast(t("sessionChecking"), { tone: "info", dismissLabel: t("dismiss") });
    return false;
  }
  pending = true;
  try {
    const { checks } = await checkSessions(request);
    const problems = checks.filter(({ platform, status }) => {
      if (status !== "missing") guest.delete(platform);
      return status !== "valid" && !(request.inputs && status === "missing" && guest.has(platform));
    });
    if (!problems.length) return true;
    return await prompt(problems);
  } finally {
    pending = false;
  }
}

function prompt(problems) {
  const dialog = $("cookie-check");
  const list = element("div", "session-list");
  const message = element("p", "session-message");
  message.setAttribute("role", "status");
  const heading = element("h2", "", t("sessionTitle"));
  heading.id = "cookie-check-title";
  const header = element("div", "dialog-heading");
  header.append(heading, element("p", "dialog-meta", t("sessionHint")));
  const actions = element("div", "dialog-actions");
  const cancel = button(t("cancel"), () => dialog.close("cancel"));
  const proceed = button(t("sessionContinue"), () => dialog.close("continue"), "primary");
  actions.append(cancel, proceed);
  dialog.replaceChildren(header, list, message, actions);
  dialog.returnValue = "";
  let busy = false;

  async function resolveRow(item, importFile) {
    if (busy) return;
    const { platform } = item;
    const name = platformName(platform, t);
    const index = problems.filter(entry => entry.status !== "valid").indexOf(item);
    busy = true;
    for (const control of dialog.querySelectorAll("button")) control.disabled = true;
    let feedback = "";
    message.textContent = t("sessionChecking");
    try {
      if (importFile) {
        const path = await pickPath("cookie");
        if (!path) return;
        const rejected = await setCookies(platform, path);
        if (rejected) {
          feedback = t("sessionRejected", { platform: name, reason: t("session_" + rejected) });
          return;
        }
        item.status = "valid";
      } else {
        const { checks } = await checkSessions({ platforms: [platform] });
        item.status = checks.find(check => check.platform === platform)?.status ?? "unknown";
        if (item.status === "unknown") feedback = t("sessionUnconfirmed", { platform: name });
        else if (item.status !== "valid") feedback = t("sessionResult", { platform: name, reason: t("session_" + item.status) });
      }
      if (item.status === "valid") {
        guest.delete(platform);
        feedback = t("sessionVerified", { platform: name });
      }
      if (problems.every(entry => entry.status === "valid")) dialog.close("continue");
    } catch (error) {
      feedback = t("sessionResult", { platform: name, reason: formatError(error, state.language) });
    } finally {
      busy = false;
      message.textContent = feedback;
      if (dialog.open) {
        cancel.disabled = proceed.disabled = false;
        render();
        // An unresolved platform stays at its index. A resolved one yields to its next neighbour.
        const controls = list.querySelectorAll("button");
        (controls[index] || controls[controls.length - 1] || cancel).focus();
      }
    }
  }

  function render() {
    list.replaceChildren();
    for (const item of problems) {
      const { platform, status } = item;
      if (status === "valid") continue;
      const name = platformName(platform, t);
      const row = element("div", "session-row");
      const copy = element("div", "cookie-copy");
      const detail = element("span", "dialog-meta", t("session_" + status));
      detail.id = "session-detail-" + platform;
      copy.append(element("strong", "", name), detail);
      const action = status === "unknown" ? "sessionRecheck" : status === "missing" ? "import" : "replace";
      const control = button(t(action), () => resolveRow(item, status !== "unknown"));
      control.setAttribute("aria-label", t(action + "Cookies", { platform: name }));
      control.setAttribute("aria-describedby", detail.id);
      row.append(copy, control);
      list.append(row);
    }
  }

  render();
  dialog.oncancel = event => { if (busy) event.preventDefault(); };
  openDialog(dialog);
  return new Promise(resolve => {
    dialog.addEventListener("close", () => {
      const proceed = dialog.returnValue === "continue";
      if (proceed) {
        for (const item of problems) if (item.status === "missing") guest.add(item.platform);
      }
      dialog.replaceChildren();
      resolve(proceed);
    }, { once: true });
  });
}
