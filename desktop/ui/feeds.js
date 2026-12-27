// Only the native sidecar schedules checks. This view reads the last saved snapshot.
import { $, button, closeDialog, element, dayKey, formatClock, formatDateTime, icon, iconButton, openDialog, reconcile, setText, toast } from "./ui.js";
import { toggleMenu } from "./menu.js";
import { emptyState } from "./tasks.js";
import { state, t } from "./store.js";
import { notice, showError } from "./feedback.js";
import { defaultFolder, pickPath, refresh, subscriptions } from "./service.js";
import { outputSummary } from "./output-values.js";

const field = id => $("feed-" + id);
const errors = { FEED_EMPTY: "feedEmpty", FEED_LIMIT: "feedOver", FEED_QUEUE: "feedQueue",
  RATE_LIMITED: "feedLimited", AUTH_REQUIRED: "feedAuth", MEMBERSHIP_REQUIRED: "feedAuth" };
let actions, active = false, snapshot, revision = 0;
const waiting = row => row.pending_count ?? row.pending.length;

function describe({ media_type: type, output_options: options, audio_format: audio }) {
  const format = type === "video" ? outputSummary(options, t) : type === "audio"
    ? t("formatLabel_" + audio) : ["SRT", options?.language, options?.secondary].filter(Boolean).join(" · ");
  return [t(type), format, options?.template].filter(Boolean).join(" · ");
}

function edit(item) {
  const dialog = field("dialog"), preset = field("profile"), save = field("save");
  const profiles = [
    { name: t("feedBase"), media_type: "video" },
    { name: t("formatLabel_source"), media_type: "audio", audio_format: "source" },
    { name: t("batchKind_subtitle"), media_type: "subtitle" },
    ...(state.settings.presets || []),
  ];
  if (item) profiles.unshift(item.profile);
  notice("feed", "");
  setText(field("heading"), t(item ? "editFeed" : "addFeed"));
  setText(save, t(item ? "savePresetName" : "addFeed"));
  field("url").value = item?.url || "";
  field("url").readOnly = !!item;
  field("auto").checked = item?.auto || false;
  setText(field("policy"), t(item ? "feedEditHint" : "feedPolicy"));
  field("interval").replaceChildren(...[15, 60, 360, 1440].map(n => new Option(t("feed" + n), n)));
  field("interval").value = item?.interval || 60;
  preset.replaceChildren(...profiles.map((p, i) => new Option(item && !i ? t("feedSaved") + " · " + p.name : p.name, i)));
  preset.onchange = () => {
    const p = profiles[preset.value];
    setText(field("profile-details"), describe(p));
    field("folder").value = p.download_dir || defaultFolder();
    window.gtdFolders(field("organize"), (zh, en) => state.language === "zh" ? zh : en,
      p.output_options ? p.output_options.organize || "" : "collection");
  };
  preset.onchange();
  field("form").onsubmit = async event => {
    event.preventDefault();
    if (save.disabled) return;
    save.disabled = true;
    const profile = profiles[preset.value];
    const body = item ? { action: "edit", id: item.id } : { action: "add", url: field("url").value.trim() };
    const ok = await sync({ ...body, interval: Number(field("interval").value), auto: field("auto").checked,
      profile: { ...profile, download_dir: field("folder").value.trim(),
        output_options: { ...profile.output_options, organize: field("organize").value } } }, "feed");
    save.disabled = false;
    if (ok) closeDialog(dialog);
    else field("notice").scrollIntoView({ block: "nearest" });
  };
  openDialog(dialog);
  field(item ? "interval" : "url").focus();
}

function review(item, previous) {
  const details = element("details", "feed-review");
  const { pending: rows, id } = item;
  const chosen = new Set(Array.from(previous?.querySelectorAll("input:checked") || [], input => input.value));
  details.open = !!previous?.open;
  details.append(element("summary", "", t("feedPending", { count: waiting(item) })));
  if (waiting(item) > rows.length) details.append(element("p", "catalog-hint", t("feedPage")));
  const list = element("div", "feed-choices");
  const boxes = rows.map(entry => {
    const label = element("label", "check"), input = element("input");
    input.type = "checkbox";
    input.value = entry.url;
    input.checked = chosen.has(input.value);
    label.append(input, element("span", "", entry.title));
    label.title = entry.title;
    list.append(label);
    return input;
  });
  const apply = action => sync({ action, id, urls: boxes.filter(b => b.checked).map(b => b.value) });
  const all = button("", () => {
    const select = !boxes.every(b => b.checked);
    for (const box of boxes) box.checked = select;
    update();
  }, "ghost compact");
  const ignore = button(t("feedIgnore"), () => apply("ignore"), "secondary compact");
  const download = button(t("downloadAction"), () => apply("download"), "primary compact", "download");
  function update() {
    const count = boxes.filter(b => b.checked).length;
    ignore.disabled = download.disabled = !count;
    setText(all.lastChild, count === boxes.length ? t("clearSelection") : t("selectAllCount", { count: boxes.length }));
    setText(download.lastChild, count ? t("submitSelected", { count }) : t("downloadAction"));
  }
  list.onchange = update;
  update();
  const tools = element("div", "catalog-tools");
  tools.append(all, ignore, download);
  details.append(list, tools);
  return details;
}

function feedRow(item, old) {
  const row = element("article", "catalog-row feed-row"), info = element("div", "catalog-copy");
  const { id, title, enabled, checked, profile } = item;
  const busy = enabled && (item.checking || !item.due);
  const mark = element("span", "catalog-icon");
  mark.append(icon(enabled ? "feed" : "pause"));
  const heading = element("strong", "", title);
  heading.title = title;
  const summary = element("span", "catalog-meta", [t("feed" + item.interval),
    t(item.auto ? "autoDownload" : "feedReview"), describe(profile)].join(" · "));
  summary.title = profile.download_dir;
  const format = checked && dayKey(checked) === dayKey(Date.now() / 1000) ? formatClock : formatDateTime;
  const status = !enabled ? t("paused") : busy ? t("feedReading") :
    t("feedChecked", { time: format(checked, state.language) });
  const line = element("span", "catalog-meta", [status, item.queued && t("feedAdded", { count: item.queued })].filter(Boolean).join(" · "));
  if (enabled && item.due) line.title = t("feedNext", { time: formatDateTime(item.due, state.language) });
  info.append(heading, summary, line);
  if (item.error && !busy) info.append(element("span", "catalog-warning", t(errors[item.error] || "feedFailed")));
  const tools = element("div", "catalog-tools");
  const check = iconButton("retry", t("feedCheck") + " · " + title, () => sync({ action: "check", id }));
  check.disabled = busy || !enabled;
  const toggle = enabled ? "pause" : "resume";
  const more = iconButton("more", t("moreFor", { name: title }), () => toggleMenu(more, () => ({
    label: t("moreActions"), align: "end", items: [
      { label: t("editFeed"), icon: "settings", run: () => edit(item) },
      { label: t("openLink"), icon: "external", run: () => actions.openSource(item.url, "subscriptions") },
      { type: "separator" },
      { label: t("removeFeed"), icon: "eye-off", danger: true,
        run: () => actions.confirmRemoval(t("removeFeed"), t("removeFeedHint", { name: title }), () => sync({ action: "remove", id })) },
    ],
  })));
  more.setAttribute("aria-haspopup", "menu");
  tools.append(check, iconButton(toggle, t(toggle + "Task", { name: title }), () => sync({ action: toggle, id })), more);
  row.append(mark, info, tools);
  if (item.pending.length) row.append(review(item, old?.querySelector("details")));
  return row;
}

function render(items) {
  const root = field("list");
  const saved = new Map(Array.from(root.children, row => [row.dataset.key, row]));
  setText($("subscriptions-summary"), t("feedCount", { count: items.filter(i => i.enabled).length,
    waiting: items.reduce((sum, i) => sum + waiting(i), 0) }));
  if (!items.length) {
    root.replaceChildren(emptyState({
      iconName: "feed", title: t("noFeeds"), hint: t("noFeedsHint") }));
    return;
  }
  const rows = items.map(item => {
    const old = saved.get(item.id), key = state.language + JSON.stringify(item);
    if (old?.snapshot === key) return old;
    const row = feedRow(item, old);
    row.dataset.key = item.id;
    row.snapshot = key;
    return row;
  });
  reconcile(root, rows);
}

async function sync(body, target = "subscriptions") {
  const request = ++revision;
  try {
    const data = await subscriptions(body);
    if (data.queued) {
      toast(t("feedAdded", { count: data.queued }), { dismissLabel: t("dismiss") });
    } else if (body?.action === "download") toast(t("feedExisting"), { dismissLabel: t("dismiss") });
    if (active && request === revision) {
      notice(target, "");
      render(data.items);
    }
    if (body) void refresh();
    return true;
  } catch (error) {
    if (!body) snapshot = null;
    showError(target, error);
    return false;
  }
}

export function initFeeds(handlers) {
  actions = handlers;
  $("add-feed").onclick = () => edit();
  field("close").onclick = field("cancel").onclick = () => closeDialog(field("dialog"));
  field("browse").onclick = async () => {
    try {
      const path = await pickPath("folder", field("folder").value.trim());
      if (path) field("folder").value = path;
    } catch (error) { showError("feed", error); }
  };
}

export function renderFeeds(s, show) {
  $("add-feed").disabled = !show;
  const badge = $("count-feeds"), count = s.feeds?.pending || 0;
  setText(badge, count > 99 ? "99+" : String(count));
  badge.hidden = !count;
  badge.closest("button").setAttribute("aria-label", t("subscriptions") + (count ? ", " + count : ""));
  const changed = !active || snapshot !== s.feeds?.revision;
  active = show;
  if (!show || !changed) return;
  snapshot = s.feeds?.revision;
  const background = s.settings.background && !s.settings.tray_error;
  setText(field("hint"), t("feedLimit") + " " + t(background ? "feedBackground" : "feedClosed"));
  sync();
}
