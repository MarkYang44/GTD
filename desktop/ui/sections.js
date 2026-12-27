// Identical time ranges and SRT language choices in the Web and desktop forms.
// Options come from the preview's allowlist. Only times and language codes leave this control.
window.gtdFolders = function (select, tr, value = "") {
  select.replaceChildren(new Option(tr("不建子文件夹", "No subfolder"), ""),
    new Option(tr("按作者", "By creator"), "author"),
    new Option(tr("按合集或频道", "By collection or channel"), "collection"),
    new Option(tr("按平台", "By platform"), "platform"));
  select.value = value;
};

window.GtdSections = function (root, tr, change) {
  root.innerHTML = `
    <div class="output-fields" data-part="languages" hidden>
      <label class="output-label"><span></span><select data-part="language"></select></label>
      <label class="output-label"><span></span><select data-part="secondary"></select></label>
    </div>
    <label class="output-label archive-choice"><span></span><select data-part="organize"></select></label>
    <label class="check"><input type="checkbox" data-part="clip"><span></span></label>
    <div data-part="range" hidden>
      <div class="output-fields">
        <label class="output-label" hidden><span></span><select data-part="chapter"></select></label>
        <label class="output-label"><span></span><input type="text" data-part="start" placeholder="00:00" maxlength="16" autocomplete="off"></label>
        <label class="output-label"><span></span><input type="text" data-part="end" placeholder="01:30" maxlength="16" autocomplete="off"></label>
      </div>
      <p class="dialog-meta field-hint" data-part="note"></p>
    </div>`;
  const part = key => root.querySelector('[data-part="' + key + '"]');
  const clip = part("clip"), start = part("start"), end = part("end"), chapter = part("chapter");
  const primary = part("language"), secondary = part("secondary");
  const organize = part("organize");
  const common = ["en", "zh-hans", "zh-hant", "ja", "ko", "es", "fr", "de", "pt", "it"];
  let current = {}, lastKey = "";

  function time(value) {
    if (typeof value === "string" && value.includes(":")) return value;
    const [whole, fraction] = String(value).split(".");
    const fields = [Math.floor(whole / 60) % 60, whole % 60];
    if (whole >= 3600) fields.unshift(Math.floor(whole / 3600));
    return fields.map(n => String(n).padStart(2, "0")).join(":") + (fraction ? "." + fraction : "");
  }

  function fillLanguages(language, other) {
    const rows = current.languages?.length ? current.languages : common.map(code => ({code}));
    const names = new Intl.DisplayNames([tr("zh", "en")], {type: "language"});
    const labels = new Map();
    for (const {code, automatic} of rows) {
      let name = code;
      try { name = names.of(code.replace(/^ai-|-orig$/g, "")) || code; } catch { /* Source-specific code */ }
      labels.set(code, name + (automatic ? tr(" · 自动", " · Auto") : ""));
    }
    for (const code of [language, other]) if (code && !labels.has(code)) labels.set(code, code);
    function fill(target, empty, value) {
      target.replaceChildren(new Option(empty, ""),
        ...Array.from(labels, ([key, label]) => new Option(label, key)));
      target.value = value || "";
    }
    fill(primary, tr("自动选择", "Auto-select"), language);
    fill(secondary, tr("无 · 单语", "None · Single language"), other);
    sync();
  }

  function sync() {
    part("range").hidden = !clip.checked;
    secondary.disabled = !primary.value;
    if (!primary.value || primary.value === secondary.value) secondary.value = "";
    for (const option of secondary.options) option.disabled = Boolean(option.value && option.value === primary.value);
    const match = (current.chapters || []).findIndex(c => time(c.start) === start.value && time(c.end) === end.value);
    chapter.value = match >= 0 ? String(match) : "";
  }

  function show(captions, plan = current) {
    current = plan;
    part("languages").hidden = !captions;
    const key = JSON.stringify([tr("zh", "en"), captions, plan.languages, plan.chapters, plan.duration]);
    if (key === lastKey) return;
    lastKey = key;
    window.gtdFolders(organize, tr, organize.value);
    for (const [control, label] of [
      [organize, tr("自动归档", "Organize files")], [clip, tr("截取片段", "Download a clip")], [chapter, tr("章节", "Chapter")],
      [start, tr("开始时间", "Start")], [end, tr("结束时间", "End")],
      [primary, tr("字幕语言", "Subtitle language")], [secondary, tr("第二语言", "Second language")],
    ]) control.parentElement.querySelector("span").textContent = label;
    chapter.parentElement.hidden = !plan.chapters?.length;
    chapter.replaceChildren(new Option(tr("自定义时间", "Custom range"), ""),
      ...(plan.chapters || []).map((c, i) => new Option((i + 1) + ". " + (c.title || time(c.start)), i)));
    const length = plan.duration ? tr("总时长 ", "Duration ") + time(plan.duration) + " · " : "";
    part("note").textContent = length + tr("输入秒数或 时:分:秒，应用到本次所选各项。", "Enter seconds or HH:MM:SS for all selected items.")
      + (captions ? "" : tr(" 切点可能略有偏差。", " Cuts may vary slightly."));
    if (captions) fillLanguages(primary.value, secondary.value);
    sync();
  }

  root.addEventListener("input", event => {
    if (event.target === chapter && chapter.value) {
      const item = current.chapters[Number(chapter.value)];
      start.value = time(item.start);
      end.value = time(item.end);
    } else if (event.target === chapter) {
      start.value = end.value = "";
    }
    sync();
    change();
  });
  return {
    show,
    fill(options = {}) {
      current = {};
      lastKey = "";
      window.gtdFolders(organize, tr, options.organize);
      clip.checked = !!options.end;
      start.value = clip.checked ? time(options.start || 0) : "";
      end.value = clip.checked ? time(options.end) : "";
      fillLanguages(options.language, options.secondary);
    },
    read(captions) {
      const values = organize.value ? {organize: organize.value} : {};
      if (clip.checked) Object.assign(values, {start: start.value.trim() || "0", end: end.value.trim()});
      if (captions && primary.value) {
        values.language = primary.value;
        if (secondary.value) values.secondary = secondary.value;
      }
      return values;
    },
    get clipping() { return clip.checked; },
  };
};
