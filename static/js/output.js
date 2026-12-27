// Browser presets are local to this origin. Only allowlisted options can be
// saved, never URLs, preview identifiers or signed source data.
(() => {
  const codecs = {h264: "H.264", hevc: "HEVC", vp9: "VP9", av1: "AV1"};

  function init(kind, control, {tr, preview, read, apply}) {
    const node = suffix => document.getElementById(kind + suffix);
    const panel = node("Output");
    const video = kind === "video";
    const captions = () => video && node("Srt").checked;
    const source = node("Source");
    const sections = window.GtdSections(node("Sections"), tr, resetConfirmation);
    let reading = false;
    const quality = node("Quality");
    const codec = node("Codec");
    const template = node("Template");
    const example = node("Example");
    const preset = node("Preset");
    const name = node("PresetName");
    const save = node("PresetSave");
    const remove = node("PresetRemove");
    const status = node("PresetStatus");
    const key = "gtd.output.v1." + kind;
    let items = [];
    let timer, generation = 0, removing = false, initial;
    try {
      const data = JSON.parse(localStorage.getItem(key));
      if (Array.isArray(data)) items = data.filter(p => p && typeof p.name === "string" && p.output).slice(0, 24);
    } catch { /* Storage may be unavailable in a private session. */ }

    function output() {
      const result = sections.read(captions());
      if (video && !captions() && quality.value && quality.value !== "best") result.quality = quality.value;
      if (video && !captions() && codec.value && codec.value !== "auto") result.codec = codec.value;
      if (template.value.trim()) result.template = template.value.trim();
      return Object.keys(result).length ? result : undefined;
    }

    function resetConfirmation() {
      removing = false;
      remove.textContent = tr("移除", "Remove");
      remove.hidden = !preset.value;
      save.textContent = preset.value && name.value.trim() === preset.value ? tr("更新", "Update") : tr("保存", "Save");
      status.hidden = true;
    }

    function refresh(selected = "") {
      preset.replaceChildren(new Option(tr("自定义", "Custom"), ""), ...items.map(p => new Option(p.name, p.name)));
      preset.value = selected;
      name.value = selected;
      resetConfirmation();
    }

    function report(message, error = false) {
      status.textContent = message;
      status.dataset.error = String(error);
      status.hidden = false;
    }

    function persist(next, selected) {
      try {
        localStorage.setItem(key, JSON.stringify(next));
        items = next;
        refresh(selected);
        report(selected ? tr("预设已保存。", "Preset saved.") : tr("预设已移除。", "Preset removed."));
      } catch {
        report(tr("浏览器无法保存预设。", "Browser storage is unavailable."), true);
      }
    }

    function resetSource() {
      source.hidden = true;
      source.replaceChildren();
      node("SourceHint").textContent = "";
      sections.show(captions(), {});
    }

    async function inspect() {
      const text = control.textarea.value;
      const inputs = text.split(/\r?\n/).map(line => line.trim()).filter(Boolean);
      const hint = node("SourceHint");
      if (!inputs.length) {
        hint.textContent = tr("请先粘贴链接。", "Paste a link first.");
        return;
      }
      const id = ++generation;
      reading = true;
      node("ReadSource").disabled = node("Apply").disabled = true;
      hint.textContent = tr("正在读取…", "Checking…");
      try {
        const response = await fetch("/api/preview", {
          method: "POST", headers: {"Content-Type": "application/json"},
          body: JSON.stringify({inputs, media_type: captions() ? "subtitle" : kind}),
        });
        const result = await response.json();
        if (id !== generation || !panel.open) return;
        const rows = result.entries?.filter(e => e.selectable || e.duplicate || e.error_code === "SUBTITLE_UNAVAILABLE");
        if (!response.ok || !rows?.length) throw new Error();
        control.inspection = {source: text, id: result.preview_id};
        source.replaceChildren(...rows.map(e => new Option(e.position + ". " + e.title, e.id)));
        source.hidden = false;
        hint.textContent = "";
      } catch {
        if (id === generation) hint.textContent = tr("读取失败，请检查链接。", "Could not read the link.");
      } finally {
        reading = false;
        node("ReadSource").disabled = false;
        if (panel.open) plan();
      }
    }

    function plan() {
      const options = output();
      const input = read();
      const fallback = options?.template && tr("自定义命名", "Custom name");
      const srt = captions();
      sections.show(srt);
      if (video) {
        node("Formats").hidden = node("QualityHint").hidden = srt;
        for (const button of panel.querySelectorAll('[data-token="quality"], [data-token="codec"]')) button.hidden = srt;
        node("SubtitleControl").hidden = node("SubtitleHint").hidden = srt;
        document.getElementById("downloadMovie").hidden = srt;
        document.getElementById("downloadSrt").hidden = !srt;
      }
      control.turboToggle.closest(".turbo-control").hidden = srt || sections.clipping;
      node("Sources").hidden = !srt && !sections.clipping;
      const mode = srt && ["SRT", options?.language, options?.secondary].filter(Boolean).join(" + ");
      const range = options?.end && options.start + " – " + options.end;
      node("OutputBadge").textContent = [mode, range, options?.quality, codecs[options?.codec], fallback].filter(Boolean).join(" · ");
      const id = ++generation;
      clearTimeout(timer);
      if (!panel.open || reading) return;
      save.disabled = node("Apply").disabled = node("Inspect").disabled = true;
      timer = setTimeout(async () => {
        try {
          const missingEnd = sections.clipping && !options.end;
          const output = {...options};
          if (missingEnd) { delete output.start; delete output.end; }
          const body = {media_type: srt ? "subtitle" : kind, audio_format: input.audioFormat,
                        subtitle_options: srt ? {} : input.subtitleOptions, output_options: output};
          if (control.inspection?.source === control.textarea.value && source.value && !node("Sources").hidden) {
            Object.assign(body, {preview_id: control.inspection.id, entry_id: source.value});
          }
          const response = await fetch("/api/output-plan", {
            method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body),
          });
          const result = await response.json();
          if (id !== generation) return;
          if (!response.ok) {
            const parts = String(result.message || result.error).split(" / ");
            example.textContent = tr(parts[0], parts[1] || parts[0]);
            example.dataset.error = "true";
            template.setAttribute("aria-invalid", "true");
            return;
          }
          sections.show(srt, result);
          if (missingEnd || (result.error_code && source.options.length === 1)) {
            example.dataset.error = "true";
            example.textContent = missingEnd ? tr("请选择章节或输入结束时间。", "Choose a chapter or enter an end time.")
              : result.error_code === "CLIP_RANGE" ? tr("片段超出时长或为直播。", "Outside the duration or live.")
              : tr("所选字幕不可用。", "Selected subtitles are unavailable.");
            return;
          }
          example.textContent = tr("示例", "Example") + " · " + result.filename;
          example.dataset.error = "false";
          template.removeAttribute("aria-invalid");
          save.disabled = node("Apply").disabled = node("Inspect").disabled = false;
        } catch {
          if (id !== generation) return;
          example.textContent = tr("暂时无法预览文件名。", "Filename preview is unavailable.");
          example.dataset.error = "true";
        }
      }, 130);
    }

    function localize() {
      if (video) {
        quality.options[0].text = tr("原画", "Best quality");
        codec.options[0].text = tr("自动", "Automatic");
      }
      template.placeholder = tr("留空使用默认文件名", "Default filename");
      const original = name.value;
      refresh(preset.value);
      name.value = original;
      resetConfirmation();
      plan();
    }

    function restore(item) {
      sections.fill(item?.output);
      resetSource();
      if (video) {
        node("Srt").checked = !!item?.srt;
        quality.value = item?.output.quality || "best";
        codec.value = item?.output.codec || "auto";
      }
      template.value = item?.output.template || "";
      if (item) apply(item);
    }

    preset.addEventListener("change", () => {
      name.value = preset.value;
      restore(items.find(p => p.name === preset.value));
      resetConfirmation();
      plan();
    });
    save.addEventListener("click", () => {
      const label = name.value.trim().normalize("NFC");
      const index = items.findIndex(p => p.name.toLowerCase() === label.toLowerCase());
      if (!label || (index >= 0 && items[index].name !== preset.value) || (index < 0 && items.length >= 24)) {
        report(tr("请填写不重复的名称，最多 24 个预设。", "Use a unique name. Save up to 24 presets."), true);
        name.focus();
        return;
      }
      const next = [...items];
      next[index < 0 ? items.length : index] = {name: label, output: output() || {}, srt: captions(), ...read()};
      persist(next, label);
    });
    remove.addEventListener("click", () => {
      if (!removing) {
        removing = true;
        remove.textContent = tr("确认移除", "Confirm");
        return;
      }
      persist(items.filter(p => p.name !== preset.value), "");
    });
    for (const button of panel.querySelectorAll("[data-token]")) {
      const token = "{" + button.dataset.token + "}";
      button.title = token;
      button.addEventListener("click", () => {
        template.focus();
        if (template.value.length - (template.selectionEnd - template.selectionStart) + token.length > template.maxLength) {
          report(tr("最多 120 个字符。", "Use up to 120 characters."), true);
          return;
        }
        template.setRangeText(token, template.selectionStart, template.selectionEnd, "end");
        resetConfirmation();
        plan();
      });
    }
    name.addEventListener("input", resetConfirmation);
    node("OpenOutput").addEventListener("click", () => {
      initial = {output: output() || {}, srt: captions(), ...read()};
      if (control.inspection?.source !== control.textarea.value) resetSource();
      refresh();
      panel.showModal();
      node("OutputFields").scrollTop = 0;
      plan();
    });
    function discard() {
      panel.close();
      restore(initial);
      plan();
    }
    panel.addEventListener("cancel", event => { event.preventDefault(); discard(); });
    node("Discard").onclick = discard;
    node("Apply").onclick = () => panel.close();
    control.card.addEventListener("input", event => {
      if (event.target === name || event.target === control.textarea || event.target === preset) return;
      resetConfirmation();
      plan();
    });
    node("ReadSource").onclick = inspect;
    if (video) node("Srt").oninput = resetSource;
    node("Inspect").onclick = () => { panel.close(); preview(); };
    document.addEventListener("gtd:languagechange", localize);
    localize();
    return {output, captions, setBusy: busy => { node("OpenOutput").disabled = busy; },
      clearClip() {
        if (sections.clipping) {
          const {start, end, ...other} = output();
          sections.fill(other);
          resetSource();
          plan();
        }
      },
    };
  }

  function describe(entry, tr) {
    const row = entry.variant;
    if (!row) return entry.filename || "";
    const size = !row.bytes ? tr("大小未知", "Size unknown") : row.bytes >= 1024 ** 3
      ? "≈" + (row.bytes / 1024 ** 3).toFixed(1) + "\u00a0GiB" : "≈" + (row.bytes / 1024 ** 2).toFixed(1) + "\u00a0MiB";
    return [row.resolution, row.fps && row.fps + " fps", codecs[row.codec], size,
      entry.codec_fallback && tr("已改用其他编码", "Preferred codec unavailable"), entry.filename].filter(Boolean).join(" · ");
  }

  window.GtdOutput = {init, describe};
})();
