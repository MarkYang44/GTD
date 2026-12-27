// Views fetch on demand. File status never runs inside the normal queue poll.
import { $, button, closeDialog, element, formatDateTime, icon, iconButton, openDialog, setText } from "./ui.js";
import { toggleMenu } from "./menu.js";
import { emptyState, platformName } from "./tasks.js";
import { PAGE_SIZE, state, t } from "./store.js";
import { notice, showError } from "./feedback.js";
import { library } from "./service.js";
import { initFeeds, renderFeeds } from "./feeds.js";

const filters = {
  kind: ["libraryAll", "video", "audio", "subtitle"],
  platform: ["allPlatforms", "youtube", "bilibili", "instagram", "local"],
  state: ["allFiles", "favorites", "notFound"],
  sort: ["byTime", "bySize", "byName"],
};
const field = key => $("library-" + key);
let items = [], limit = PAGE_SIZE, expanded = "", serial = 0, revision = "";
let actions, view = "";

function confirmRemoval(title, message, run) {
  const dialog = $("remove-dialog");
  setText($("remove-title"), title);
  setText($("remove-help"), message);
  $("remove-item").onclick = () => { closeDialog(dialog); run(); };
  openDialog(dialog);
}

function fileRow(item) {
  const row = element("article", "catalog-row");
  row.dataset.key = item.id;
  const mark = element("span", "catalog-icon");
  mark.append(icon(item.media_type === "subtitle" ? "captions" : item.media_type));
  const summary = element("button", "catalog-copy");
  summary.type = "button";
  summary.title = item.path;
  const missing = item.bytes == null;
  const details = element("div", "catalog-detail");
  const path = element("code", "path", item.path);
  details.append(path);
  const extra = [item.collection, item.resolution, item.format, formatDateTime(item.created, state.language)];
  details.append(element("p", "", extra.filter(Boolean).join(" · ")));
  function toggle(open) {
    details.hidden = !open;
    summary.setAttribute("aria-expanded", String(open));
  }
  toggle(expanded === item.id);
  summary.onclick = () => {
    if (expanded && expanded !== item.id) $("media-list").querySelector('[aria-expanded="true"]')?.click();
    expanded = details.hidden ? item.id : "";
    toggle(Boolean(expanded));
  };
  const info = element("span", "catalog-meta");
  const size = element("span", missing ? "catalog-warning" : "", missing ? t("notFound") : window.gtdSize(item.bytes, 2));
  info.append(size, " · ", [platformName(item.platform, t), item.uploader, t(item.media_type)].filter(Boolean).join(" · "));
  summary.append(element("strong", "", item.name), info);

  const tools = element("div", "catalog-tools");
  const favorite = iconButton("star", t(item.favorite ? "unfavorite" : "favorite", item), () =>
    change(item, item.favorite ? "unfavorite" : "favorite"), "favorite");
  favorite.setAttribute("aria-pressed", String(item.favorite));
  const reveal = iconButton("folder", t("revealTask", item), () => actions.revealPath(item.path, "library"));
  reveal.disabled = missing;
  const more = iconButton("more", t("moreFor", item), () => toggleMenu(more, () => ({
    label: t("moreActions"), align: "end", items: [
      item.media_type === "video" && !missing && { label: t("mediaTools"), icon: "settings",
        run: () => actions.mediaTools(item.path, true) },
      { label: t("copyPath"), icon: "copy", run: () => actions.copyValue(item.path, "path") },
      item.url && { label: t("openLink"), icon: "external", run: () => actions.openSource(item.url, "library") },
      item.url && { label: t("copyLink"), icon: "link", run: () => actions.copyValue(item.url, "link") },
      { type: "separator" },
      { label: t("forgetFile"), icon: "eye-off", danger: true,
        run: () => confirmRemoval(t("forgetFile"), t("forgetHint", item), () => change(item, "forget")) },
    ],
  })));
  more.setAttribute("aria-haspopup", "menu");
  tools.append(favorite, reveal, more);
  row.append(mark, summary, tools, details);
  return row;
}

function list() {
  const query = field("search").value.trim().toLowerCase();
  const matches = items.filter(item =>
    (!field("kind").value || item.media_type === field("kind").value)
    && (!field("platform").value || item.platform === field("platform").value)
    && (!field("state").value || (field("state").value === "favorites" ? item.favorite : item.bytes == null))
    && (!query || [item.path, item.title, item.uploader, item.collection].some(s => s?.toLowerCase().includes(query))));
  if (field("sort").value === "bySize") matches.sort((a, b) => (b.bytes ?? -1) - (a.bytes ?? -1));
  if (field("sort").value === "byName") matches.sort((a, b) => a.name.localeCompare(b.name, state.language, { numeric: true }));
  const size = matches.length && matches.every(file => file.bytes == null) ? t("notFound") :
    window.gtdSize(matches.reduce((sum, file) => sum + (file.bytes || 0), 0), 2);
  setText(field("summary"), t("librarySummary", { count: matches.length, size }));
  const nodes = matches.slice(0, limit).map(fileRow);
  if (matches.length > limit) nodes.push(button(t("showMore", { count: Math.min(PAGE_SIZE, matches.length - limit) }),
    () => { limit += PAGE_SIZE; list(); }, "ghost"));
  if (!nodes.length) nodes.push(emptyState({ iconName: items.length ? "search" : "library",
    title: t(items.length ? "noFiles" : "libraryEmpty"), hint: items.length ? "" : t("libraryHint") }));
  const root = $("media-list");
  const active = document.activeElement;
  const key = active.closest(".catalog-row")?.dataset.key;
  const slot = [...(active.parentElement?.children || [])].indexOf(active);
  root.replaceChildren(...nodes);
  if (key && active.matches(".icon-button, .catalog-copy")) {
    const next = nodes.find(n => n.dataset.key === key);
    (active.matches(".catalog-copy") ? next?.querySelector(".catalog-copy")
      : next?.querySelector(".catalog-tools")?.children[slot])?.focus({ preventScroll: true });
  }
}

async function change(item, action) {
  try {
    await library({ id: item.id, action });
    if (action === "forget") items = items.filter(x => x.id !== item.id);
    else for (const entry of items) if (entry.id === item.id) entry.favorite = action === "favorite";
    list();
  } catch (error) { showError("library", error); }
}

async function loadLibrary() {
  const request = ++serial;
  notice("library", "");
  field("refresh").disabled = true;
  if (!items.length) setText(field("summary"), t("libraryLoading"));
  try {
    const data = await library();
    if (request !== serial) return;
    items = data.items;
    list();
  } catch (error) {
    if (request === serial) {
      setText(field("summary"), "");
      showError("library", error);
    }
  } finally { if (request === serial) field("refresh").disabled = false; }
}

export function initCatalog(handlers) {
  actions = { ...handlers, confirmRemoval };
  initFeeds(actions);
  $("keep-item").onclick = () => closeDialog($("remove-dialog"));
  field("refresh").onclick = loadLibrary;
  for (const key of ["search", ...Object.keys(filters)]) field(key).oninput = () => {
    limit = PAGE_SIZE;
    list();
  };
}

export function renderCatalog(s) {
  const current = s.connection === "ready" ? s.view : "";
  const entered = current !== view;
  view = current;
  renderFeeds(s, current === "subscriptions");
  if (current !== "library") return;
  if (entered) {
    for (const [key, options] of Object.entries(filters)) {
      const control = field(key), value = control.value;
      control.replaceChildren(...options.map((id, i) =>
        new Option(key === "platform" && i ? platformName(id, t) : t(id), i ? id : "")));
      control.value = value;
    }
    field("refresh").title = t("rescan");
  }
  const completed = s.batches.filter(b => b.completed).map(b => b.id + b.completed).join();
  if (entered || revision !== completed) {
    revision = completed;
    loadLibrary();
  }
}
