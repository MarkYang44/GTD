// A single editor for the native file reference and the Web upload.
// Only trusted interface strings enter templates. File and stream metadata use textContent.
window.gtdMediaTools = async function ({name, tr, inspect, submit, errorText, audioFormat, destination, pickFolder}) {
  if (document.getElementById("media-editor")) return;
  const dialog = document.createElement("dialog");
  dialog.id = "media-editor";
  dialog.className = "media-editor";
  dialog.setAttribute("aria-labelledby", "media-title");
  const get = id => dialog.querySelector("#media-" + id);
  const button = (id, label) => `<button type="button" id="media-${id}">${label}</button>`;
  const select = (id, label) => `<label>${label}<select id="media-${id}"></select></label>`;
  const timeField = (id, label) => `<div><label for="media-${id}">${label}</label>
    <input id="media-${id}" type="text" maxlength="16" autocomplete="off">
    ${button("mark-" + id, tr("取当前", "Set here"))}</div>`;
  const coords = ["width", "height", "x", "y"];
  const coordLabels = [tr("宽", "Width"), tr("高", "Height"), "X", "Y"];
  dialog.innerHTML = `
    <div class="me-header">
      <div><h2 id="media-title">${tr("媒体工具", "Media tools")}</h2><p id="media-name"></p></div>
      <div class="me-switch" role="group" aria-label="${tr("导出类型", "Export type")}" hidden>
        ${button("video", tr("视频", "Video"))}${button("audio", tr("提取音轨", "Audio"))}
      </div>
    </div>
    <p id="media-loading" role="status">${tr("正在读取视频…", "Reading video…")}</p>
    <div class="me-body" hidden>
      <div class="me-stack">
        <div id="media-preview"><canvas id="media-frame"></canvas><span id="media-no-frame" hidden></span></div>
        <div class="me-scrub">
          <output id="media-position" for="media-seek"></output>
          <input type="range" id="media-seek" aria-label="${tr("预览位置", "Preview position")}" min="0" step="0.001" value="0">
          <span id="media-total"></span>
        </div>
        <div id="media-meta"></div>
        <div id="media-trim" class="me-stack">
          <div class="me-line"><strong>${tr("截取片段", "Trim")}</strong>${button("reset", tr("重置时间", "Reset range"))}</div>
          <div class="me-times">${timeField("start", tr("开始", "Start"))}${timeField("end", tr("结束", "End"))}</div>
        </div>
      </div>
      <div class="me-stack">
        <div id="media-settings" class="me-stack">
          <div class="me-pair">
            ${select("quality", tr("视频压缩", "Compression"))}
            ${select("limit", tr("最大高度", "Max height"))}
          </div>
          ${select("crop", tr("画面裁切", "Crop"))}
          <div id="media-custom" class="me-stack" hidden>
            <div class="me-coords">${coords.map((id, i) => `<label>${coordLabels[i]}<input id="media-${id}"
              type="number" min="${i < 2 ? 16 : 0}" step="2"></label>`).join("")}</div>
            <p>${tr("拖动画面或按方向键移动选框，按 2 像素对齐。", "Drag the selection or use arrow keys. Values snap to even pixels.")}</p>
          </div>
          ${select("sound", tr("保留音轨", "Audio in video"))}
          <p><span id="media-estimate"></span>${tr("保留原文件，实际大小会因编码而异。", "Keeps the original. Actual size may vary.")}</p>
        </div>
        <div id="media-tracks" class="me-stack" hidden>
          ${select("format", tr("音频格式", "Audio format"))}
          <div class="me-line"><strong>${tr("每条音轨单独保存", "One file per track")}</strong>${button("all", "")}</div>
          <div id="media-track-list"></div>
          <p id="media-note"></p>
        </div>
        <div id="media-destination" hidden>
          <span>${tr("保存到", "Save to")}</span><div class="me-line"><b></b>${button("choose", tr("更改…", "Change…"))}</div>
        </div>
      </div>
    </div>
    <div class="me-footer">
      <p role="alert" id="media-error" hidden></p>
      <div id="media-summary" role="status"></div>
      ${button("cancel", tr("取消", "Cancel"))}<button type="button" id="media-export" disabled></button>
    </div>`;
  const title = get("name");
  title.textContent = title.title = name;
  const body = dialog.querySelector(".me-body");
  const mode = dialog.querySelector(".me-switch");
  const cancel = get("cancel"), confirm = get("export"), error = get("error");
  const showError = text => { error.textContent = text; error.hidden = !text; };
  const focus = document.activeElement;
  let saving = false, video = true;
  cancel.onclick = () => dialog.close();
  dialog.oncancel = event => { if (saving) event.preventDefault(); };
  dialog.onclose = () => {
    dialog.remove();
    if (focus?.isConnected && document.activeElement === document.body) focus.focus({preventScroll: true});
  };
  confirm.textContent = tr("导出视频", "Export video");
  document.body.append(dialog);
  dialog.showModal();
  let info;
  try { info = await inspect(0); }
  catch (e) {
    get("loading").textContent = errorText(e);
    cancel.textContent = tr("关闭", "Close");
    confirm.hidden = true;
    return;
  }
  if (!dialog.open) return;
  const {width, height, duration, tracks} = info;
  const selectOptions = (id, entries, value) => {
    const el = get(id);
    el.replaceChildren(...entries.map(([key, label]) => new Option(label, key)));
    if (value !== undefined) el.value = value;
    return el;
  };
  const quality = selectOptions("quality", [["small", tr("更小体积", "Smaller file")],
    ["balanced", tr("均衡", "Balanced")], ["high", tr("更高画质", "Higher quality")]], "balanced");
  const limit = selectOptions("limit", [[0, tr("原始高度", "Original")],
    ...[2160, 1440, 1080, 720, 480].filter(n => n < height).map(n => [n, n + "p"])], height > 1080 ? 1080 : 0);
  const crop = selectOptions("crop", [["", tr("保留原画面", "Full frame")], ...["16:9", "9:16", "1:1", "4:3"].map(r => [r, r]),
    ["custom", tr("自定义", "Custom")]]);
  const format = selectOptions("format", [["source", tr("原始音轨", "Original audio")], ["mp3", "MP3 V0"]], audioFormat || "source");
  const defaultTrack = Math.max(0, tracks.findIndex(track => track.default));
  const labels = tracks.map((track, i) => {
    const description = [track.title, track.language === "und" ? "" : track.language,
      track.codec.toUpperCase(), track.channels && track.channels + " ch", track.default && tr("默认", "Default")];
    return [i + 1, `${i + 1} · ` + description.filter(Boolean).join(" · ")];
  });
  const sound = selectOptions("sound", [["mute", tr("静音", "Mute")], ...labels,
    ...(labels.length > 1 && labels.length <= 100 ? [["all", tr("全部音轨", "All tracks")]] : [])], labels.length ? defaultTrack + 1 : "mute");
  get("audio").disabled = sound.disabled = !tracks.length;
  if (!tracks.length) sound.options[0].text = tr("此视频没有音轨", "No audio tracks");
  const checks = labels.map(([n, text]) => {
    const label = document.createElement("label");
    const box = document.createElement("input");
    box.type = "checkbox";
    box.checked = n === defaultTrack + 1;
    label.append(box, text);
    get("track-list").append(label);
    return box;
  });
  get("all").onclick = () => {
    const selected = checks.some(box => !box.checked);
    checks.forEach(box => { box.checked = selected; });
    refresh();
  };
  function folder() {
    const el = get("destination").querySelector("b");
    el.textContent = el.title = destination;
  }
  if (destination && pickFolder) {
    get("destination").hidden = false;
    folder();
    get("choose").onclick = async () => {
      try { destination = await pickFolder(destination) || destination; folder(); }
      catch (e) { showError(errorText(e)); }
    };
  }

  const clock = n => {
    const [seconds, ms] = n.toFixed(3).split(".");
    const fields = [Math.floor(seconds / 60) % 60, seconds % 60];
    if (seconds >= 3600) fields.unshift(Math.floor(seconds / 3600));
    return fields.map(v => String(v).padStart(2, "0")).join(":") + (Number(ms) ? "." + ms.replace(/0+$/, "") : "");
  };
  const parse = text => /^\d{1,6}(?::[0-5]?\d){0,2}(?:\.\d{1,3})?$/.test(text.trim())
    ? Number(text.trim().split(":").reduce((n, field) => n * 60 + Number(field), 0).toFixed(3)) : NaN;
  const start = get("start"), end = get("end"), seek = get("seek"), canvas = get("frame");
  const ctx = canvas.getContext("2d"), frame = new Image();
  const even = n => Math.floor(n / 2) * 2;
  const fields = coords.map(get);
  const rect = () => fields.map(el => el.valueAsNumber);
  const setRect = values => fields.forEach((el, i) => { el.value = values[i]; });
  function center() {
    const [a, b] = crop.value.split(":").map(Number);
    const w = even(a ? Math.min(width, height * a / b) : width);
    const h = even(a ? Math.min(height, width * b / a) : height);
    setRect([w, h, even((width - w) / 2), even((height - h) / 2)]);
  }
  center();
  crop.oninput = () => { if (crop.value !== "custom") center(); };
  for (const el of fields.slice(0, 2)) el.oninput = () => { crop.value = "custom"; };
  function paint() {
    if (!frame.naturalWidth) return;
    ctx.drawImage(frame, 0, 0, canvas.width, canvas.height);
    if (video && crop.value) {
      const [w, h, x, y] = rect().map((n, i) => n * (i % 2 ? canvas.height / height : canvas.width / width));
      ctx.fillStyle = "rgba(0,0,0,.60)";
      ctx.beginPath();
      ctx.rect(0, 0, canvas.width, canvas.height);
      ctx.rect(x, y, w, h);
      ctx.fill("evenodd");
      ctx.lineWidth = 2;
      ctx.strokeStyle = "#fff";
      ctx.strokeRect(x, y, w, h);
    }
  }
  function move(x, y) {
    const [w, h] = rect();
    if (!video || !crop.value || !Number.isFinite(w + h + x + y)) return;
    setRect([w, h, even(Math.max(0, Math.min(width - w, x))), even(Math.max(0, Math.min(height - h, y)))]);
    refresh();
  }
  let drag;
  canvas.onpointerdown = event => {
    if (canvas.tabIndex < 0) return;
    canvas.setPointerCapture(event.pointerId);
    drag = [event.clientX, event.clientY, ...rect().slice(2)];
  };
  canvas.onpointermove = event => {
    if (!drag || !canvas.hasPointerCapture(event.pointerId)) return;
    const [x0, y0, x, y] = drag, box = canvas.getBoundingClientRect();
    move(x + (event.clientX - x0) * width / box.width, y + (event.clientY - y0) * height / box.height);
  };
  canvas.onkeydown = event => {
    const delta = {ArrowUp:[0,-1], ArrowDown:[0,1], ArrowLeft:[-1,0], ArrowRight:[1,0]}[event.key];
    if (!delta) return;
    event.preventDefault();
    const [, , x, y] = rect(), step = event.shiftKey ? 10 : 2;
    move(x + delta[0] * step, y + delta[1] * step);
  };
  canvas.setAttribute("aria-label", tr("画面预览，裁切时可用方向键移动", "Preview. Use arrow keys to move the crop."));
  frame.onerror = () => preview("");
  frame.onload = () => {
    canvas.width = frame.naturalWidth;
    canvas.height = frame.naturalHeight;
    paint();
  };
  function preview(data) {
    if (data) {
      canvas.hidden = false;
      get("no-frame").hidden = true;
      frame.src = data;
    }
    else {
      canvas.hidden = true;
      get("no-frame").hidden = false;
      get("no-frame").textContent = tr("此处没有可用画面", "No preview at this time");
    }
  }
  preview(info.frame);
  get("meta").textContent = [`${width} × ${height}`, info.codec?.toUpperCase(), info.fps && info.fps + " fps",
    window.gtdSize(info.bytes)].filter(Boolean).join(" · ");
  get("total").textContent = duration ? clock(duration) : "—";
  get("trim").hidden = seek.disabled = !duration;
  seek.max = duration;
  get("position").textContent = clock(0);
  // Keep one FFmpeg seek in flight. A drag only needs the latest frame.
  let timer, reading = false;
  async function readFrame() {
    if (reading || !dialog.open) return;
    reading = true;
    const position = seek.value;
    const at = Math.max(0, Math.min(Number(position), duration - 1 / (info.fps || 25)));
    try {
      const next = await inspect(Number(at.toFixed(3)), info);
      if (dialog.open && position === seek.value) preview(next.frame);
    } catch (e) {
      if (position === seek.value) showError(errorText(e));
    } finally {
      reading = false;
      if (dialog.open && position !== seek.value) seek.oninput();
    }
  }
  seek.oninput = () => {
    get("position").textContent = clock(Number(seek.value));
    clearTimeout(timer);
    timer = setTimeout(readFrame, 120);
  };
  function reset() { start.value = clock(0); end.value = clock(duration); refresh(); }
  get("reset").onclick = reset;
  for (const id of ["start", "end"]) {
    get("mark-" + id).onclick = () => { get(id).value = clock(Number(seek.value)); refresh(); };
    get("mark-" + id).setAttribute("aria-label", id === "start" ? tr("将当前时间设为开始", "Set start here") : tr("将当前时间设为结束", "Set end here"));
  }
  function refresh() {
    const a = parse(start.value), b = parse(end.value);
    const [w, h, x, y] = rect(), cropping = video && !!crop.value;
    const tracks = checks.flatMap((box, i) => box.checked ? [i + 1] : []);
    const options = {};
    let message = "";
    if (duration && !(a >= 0 && a < b && b <= duration)) message = tr("请在视频时长内选择起止时间，结束须晚于开始。", "Choose a range within the video. End must be after start.");
    if (a || b !== duration) Object.assign(options, {start: a, end: b});
    get("video").setAttribute("aria-pressed", String(video));
    get("audio").setAttribute("aria-pressed", String(!video));
    get("tracks").hidden = video;
    get("settings").hidden = !video;
    get("custom").hidden = !cropping;
    canvas.tabIndex = cropping ? 0 : -1;
    if (video) {
      if (cropping && (rect().some(n => !Number.isInteger(n) || n % 2) || Math.min(w, h) < 16 ||
          x < 0 || y < 0 || w + x > width || h + y > height)) {
        message = tr("请使用画面内的偶数像素，宽高至少为 16。", "Use even pixels within the frame. Minimum size is 16 × 16.");
      }
      if (cropping) options.crop = rect().join(":");
      options.tracks = Number(sound.value) ? [Number(sound.value)] : sound.value;
      options.quality = quality.value;
      options.height = Number(limit.value);
    } else {
      if (!tracks.length || tracks.length > 100) message = tr("请选择 1 到 100 条音轨。", "Select 1–100 tracks.");
      options.tracks = tracks;
      get("all").textContent = tracks.length === checks.length ? tr("清空", "Clear") : tr("全选", "Select all");
      get("note").textContent = format.value === "source" ?
        tr("直接复制音轨，剪切点可能略有偏差。", "Copies the stream. Trim points may vary slightly.") :
        tr("转换为 MP3 V0。多声道将混音为立体声。", "MP3 V0. Multichannel tracks are mixed to stereo.");
    }
    const scale = Math.min(1, (options.height || h) / h);
    const size = n => Math.min(even(n), Math.max(2, Math.round(n * scale / 2) * 2));
    const output = video ? `MP4 · ${size(w)} × ${size(h)}` : tr(`${tracks.length} 条音轨`, `${tracks.length} track${tracks.length === 1 ? "" : "s"}`);
    if (video && info.rates) {
      const [source, pixels] = info.rates[quality.value];
      const kbps = Math.max(100, Math.min(source || Infinity, pixels * size(w) * size(h)));
      const count = sound.value === "mute" ? 0 : sound.value === "all" ? checks.length : 1;
      const bytes = (kbps + 128 * count) * (b - a) * 125;
      get("estimate").textContent = message || !duration ? "" :
        tr("预计 ", "Estimated ") + window.gtdSize(bytes) + " · ";
    }
    get("summary").textContent = message ? "" : [output, duration && clock(b - a)].filter(Boolean).join(" · ");
    showError(message);
    confirm.textContent = video ? tr("导出视频", "Export video") : tr("提取音轨", "Extract tracks");
    confirm.disabled = saving || !!message;
    paint();
    return {media_type: video ? "video" : "audio", audio_format: video ? "source" : format.value, options};
  }
  get("video").onclick = () => { video = true; refresh(); };
  get("audio").onclick = () => { video = false; refresh(); };
  body.oninput = event => { if (event.target !== seek) refresh(); };
  confirm.onclick = async () => {
    if (saving) return;
    const data = refresh();
    if (confirm.disabled) return;
    saving = cancel.disabled = confirm.disabled = mode.inert = body.inert = true;
    confirm.textContent = tr("正在加入队列…", "Queuing…");
    try {
      await submit(data, info, destination);
      dialog.close();
    } catch (e) {
      saving = cancel.disabled = mode.inert = body.inert = false;
      refresh();
      showError(errorText(e));
    }
  };
  mode.hidden = body.hidden = false;
  get("loading").hidden = true;
  reset();
  get("video").focus();
};
