(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const tr = (zh, en) => window.GtdLanguage?.language === 'en' ? en : zh;
  const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const KEY = 'gtd_extract_batch_v1';
  const errors = {
    UPLOAD_TOO_LARGE: ['视频超过 2 GiB，请选择较小的文件。', 'This video exceeds 2 GiB. Choose a smaller file.'],
    UPLOAD_STORAGE_FULL: ['暂存空间不足，请稍后重试。', 'Upload storage is full. Try again later.'],
    INVALID_UPLOAD: ['请选择一个非空的视频文件。', 'Choose one nonempty video file.'],
    INVALID_MEDIA_OPTIONS: ['请检查时间范围、裁切和音轨设置。', 'Check the trim range, crop and track selection.'],
    INVALID_MEDIA: ['无法读取此视频，请检查文件是否完整。', 'This video could not be read. Check that the file is complete.'],
    NO_AUDIO: ['此视频没有音轨，请选择其他视频。', 'This video has no audio track. Choose another video.'],
    INPUT_EXPIRED: ['输入文件已过期或丢失，请重新上传。', 'The input file expired or is missing. Upload it again.'],
    FFMPEG_MISSING: ['服务缺少 FFmpeg 或 ffprobe，安装后重试。', 'FFmpeg or ffprobe is missing on the server. Install it and retry.'],
    EXTRACTION_FAILED: ['媒体导出失败，请重试或选择其他视频。', 'Media export failed. Retry or choose another video.'],
    NETWORK_ERROR: ['连接失败，请检查网络后刷新历史。', 'Connection failed. Check your network and refresh history.'],
    UPLOAD_CANCELLED: ['上传已取消。', 'Upload cancelled.'],
    BATCH_NOT_FOUND: ['找不到此任务，请刷新历史或重新上传。', 'This batch is unavailable. Refresh history or upload again.'],
    TASK_NOT_FOUND: ['找不到此任务，请刷新历史。', 'This task is unavailable. Refresh history.'],
    TASK_STATE_CONFLICT: ['任务状态已改变，请刷新后重试。', 'The task status changed. Refresh and try again.'],
    INVALID_TASK_ACTION: ['任务状态已改变，请刷新后重试。', 'The task status changed. Refresh and try again.']
  };
  let inspected = null, busy = false;
  let file = null, xhr = null, batchId = '', batch = null, history = [], timer = null, failures = 0, generation = 0;
  let uploadPercent = 0, uploadStage = '', currentError = null, historyLoading = false;
  const errorText = error => {
    const pair = errors[error?.error_code];
    return pair ? tr(...pair) : (window.GtdLanguage?.language === 'en' ? 'The operation failed. Refresh and try again.' : [error?.message, error?.suggestion].filter(Boolean).join(' ') || '操作失败，请刷新后重试。');
  };
  function showError(error) { currentError = error; $('extract-error').hidden = !error; $('extract-error').textContent = error ? errorText(error) : ''; }
  function persist() { try { if (batchId) localStorage.setItem(KEY, batchId); else localStorage.removeItem(KEY); } catch (_) {} }
  function renderFile() { $('selected-file').textContent = file ? `${file.name} · ${window.gtdSize(file.size)}` : ''; }
  function setHistoryFeedback(text) { $('history-feedback').textContent = text; $('history-feedback').hidden = !text; }
  function choose(files) {
    if (busy) return;
    file = inspected = null;
    uploadStage = ""; renderUpload();
    if (files.length !== 1 || !files[0].size) showError({error_code: 'INVALID_UPLOAD'});
    else if (files[0].size > 2 * 1024 ** 3) showError({error_code: 'UPLOAD_TOO_LARGE'});
    else { file = files[0]; showError(null); }
    renderFile();
  }
  function renderUpload() {
    $('upload-state').hidden = !uploadStage;
    $('upload-progress').value = uploadPercent;
    $('upload-label').textContent = uploadStage === 'reading' ? tr('上传完成，正在读取视频…', 'Upload complete. Reading video…') : uploadStage === 'sent' ? tr('上传完成，正在加入队列…', 'Upload complete. Adding to the queue…') : uploadStage === 'queued' ? tr('上传完成，已加入队列。可继续选择其他视频。', 'Upload complete and queued. You can choose another video.') : `${tr('上传视频', 'Uploading video')} · ${uploadPercent}%`;
  }
  async function request(url, options = {}) {
    try {
      const response = await window.GtdTaskApi.fetchJson(url, options);
      if (!response.ok) throw response.data;
      return response.data;
    } catch (error) { throw error?.error_code ? error : {error_code: 'NETWORK_ERROR'}; }
  }
  function statusLabel(status) {
    const labels = {queued:['等待中','Queued'], running:['导出中','Exporting'], paused:['已暂停','Paused'], completed:['已完成','Completed'], failed:['失败','Failed'], cancelled:['已取消','Cancelled']};
    return tr(...(labels[status] || ['处理中','Processing']));
  }
  function renderTasks() {
    if (!batch) { $('extract-tasks').innerHTML = `<div class="empty-state"><p>${tr('导出视频或音轨后，任务会显示在这里。', 'Video and audio exports will appear here.')}</p></div>`; $('extract-summary').textContent = ''; return; }
    const tasks = Array.isArray(batch.tasks) ? batch.tasks : [];
    $('extract-summary').textContent = `${tasks.filter(t => t.status === 'completed').length} / ${tasks.length} ${tr('已完成', 'completed')}`;
    $('extract-tasks').innerHTML = '<ul class="task-list">' + tasks.map((task, i) => {
      const status = ['queued','running','paused','completed','failed','cancelled'].includes(task.status) ? task.status : 'running';
      const result = task.result || {};
      let detail = '';
      if (status === 'running') {
        const {percent_text, speed_text, eta_text} = task.progress || {};
        const percent = parseFloat(percent_text);
        const metrics = [tr('导出进度', 'Export progress'), Number.isFinite(percent) ? percent_text : tr('处理中…', 'Processing…'),
          speed_text, eta_text && tr('剩余 ' + eta_text, eta_text + ' left')].filter(Boolean);
        detail = `<div class="task-meta">${esc(metrics.join(' · '))}<progress max="100" ${Number.isFinite(percent) ? `value="${Math.max(0, Math.min(100, percent))}"` : ''} aria-label="${tr('导出进度', 'Export progress')}"></progress></div>`;
      } else if (status === 'queued') detail = `<div class="task-meta">${tr('等待队列中的可用位置', 'Waiting for an available queue slot')}</div>`;
      else if (status === 'failed') detail = `<div class="task-error">${esc(errorText(task.error))}</div>`;
      else if (status === 'completed') detail = `<div class="task-meta">${esc(result.format || '—')} · ${esc([result.resolution, result.vcodec, result.acodec].filter(Boolean).join(" · ") || '—')} · ${esc(result.filesize || '—')}</div>${result.filepath ? `<div class="task-path"><span>${tr('保存位置', 'Saved to')}</span><span class="task-path-value">${esc(result.filepath)}</span></div>` : ''}`;
      let actions = '';
      const labels = {pause:tr('暂停','Pause'), resume:tr('继续','Resume'), cancel:tr('取消','Cancel'), retry:tr('重试','Retry')};
      for (const [action, label] of Object.entries(labels)) {
        if (task[`can_${action}`] && !(action === 'retry' && task.can_resume)) actions += `<button type="button" class="task-action" data-task="${esc(task.id)}" data-action="${action}">${label}</button>`;
      }
      if (status === 'completed' && typeof result.download_url === 'string' && result.download_url.startsWith('/api/extract-audio/') && !result.download_url.startsWith('//')) actions += `<a class="task-action" href="${esc(result.download_url)}" download>${task.media_type === 'video' ? tr('下载视频', 'Download video') : tr('下载音频', 'Download audio')}</a>`;
      const spinner = status === 'running' ? '<span class="spinner" aria-hidden="true"></span>' : '';
      return `<li class="task-item status-${status}"><span class="task-index">${String(i + 1).padStart(2,'0')}</span><div class="task-body"><div class="task-heading"><span class="task-name">${esc(result.title || task.title || task.url || tr('本地视频', 'Local video'))}</span><span class="badge badge-${status}">${spinner}${statusLabel(status)}</span></div>${detail}<div class="task-actions">${actions}</div></div></li>`;
    }).join('') + '</ul>';
  }
  function renderHistory() {
    $('extract-history').innerHTML = `<option value="">${tr('选择历史任务', 'Select a saved batch')}</option>` + history.map(item => `<option value="${esc(item.id)}">${esc(new Date(item.created_at * 1000).toLocaleString(window.GtdLanguage?.language === 'en' ? 'en-US' : 'zh-CN'))} · ${item.completed || 0}/${item.total || 1} ${tr('已完成', 'completed')}</option>`).join('');
    $('extract-history').value = batchId;
  }
  async function refreshHistory() {
    if (historyLoading) return;
    historyLoading = true; $('refresh-history').disabled = true;
    try { const data = await request('/api/extract-audio/batches'); history = data.batches || []; renderHistory(); setHistoryFeedback(''); }
    catch (error) { setHistoryFeedback(errorText(error)); }
    finally { historyLoading = false; $('refresh-history').disabled = false; }
  }
  async function poll(token) {
    if (!batchId || token !== generation) return;
    const requested = batchId;
    try {
      const data = await request(`/api/batch/${encodeURIComponent(requested)}`);
      if (token !== generation) return;
      batch = data; failures = 0; renderTasks(); setHistoryFeedback('');
      if ((data.tasks || []).some(task => ['queued','running','running_uninterruptible'].includes(task.status))) timer = setTimeout(() => poll(token), 1200);
      else refreshHistory();
    } catch (error) {
      if (token !== generation) return;
      failures += 1; setHistoryFeedback(errorText(error));
      if (failures < 6 && error.error_code !== 'BATCH_NOT_FOUND') timer = setTimeout(() => poll(token), window.GtdTaskApi.backoffDelay(1500, failures));
    }
  }
  function selectBatch(id) { clearTimeout(timer); generation += 1; failures = 0; batchId = id; batch = null; persist(); renderHistory(); renderTasks(); if (id) poll(generation); }
  $('video-file').addEventListener('change', e => choose(e.target.files));
  const drop = $('extract-drop');
  ['dragenter','dragover'].forEach(name => drop.addEventListener(name, e => { e.preventDefault(); if (!busy) drop.classList.add('drag-over'); }));
  ['dragleave','drop'].forEach(name => drop.addEventListener(name, e => { e.preventDefault(); drop.classList.remove('drag-over'); }));
  drop.addEventListener('drop', e => { choose(e.dataTransfer.files); });
  const endpoint = '/api/extract-audio';
  const format = () => document.querySelector('input[name="audio_format"]:checked').value;
  function queued(result) {
    uploadStage = 'queued'; uploadPercent = 100; file = inspected = null;
    $('video-file').value = '';
    renderFile(); renderUpload(); selectBatch(result.batch_id); refreshHistory();
  }
  async function post(body, path = endpoint) {
    try {
      return await request(path, {method:'POST', body: JSON.stringify(body),
        headers: {'Content-Type':'application/json'}, timeoutMs: 55000});
    } catch (error) {
      if (error.error_code === 'INPUT_EXPIRED') inspected = null;
      throw error;
    }
  }
  function editor() {
    const initial = inspected;
    window.gtdMediaTools({
      name: file.name, tr, errorText, audioFormat: format(),
      inspect: (at, info) => info ? post({key: initial.key, at}, endpoint + '/inspect') : initial,
      submit: async data => queued(await post({...data, key: initial.key})),
    });
  }
  function upload(edit) {
    return new Promise((resolve, reject) => {
      const data = new FormData();
      data.append('video', file);
      data.append('audio_format', format());
      xhr = new XMLHttpRequest();
      xhr.open('POST', edit ? endpoint + '/inspect' : endpoint);
      xhr.timeout = 30 * 60 * 1000;
      xhr.responseType = 'json';
      $('upload-cancel').hidden = false;
      uploadStage = 'uploading'; uploadPercent = 0; renderUpload();
      xhr.upload.onprogress = event => {
        if (!event.lengthComputable) return;
        uploadPercent = Math.round(100 * event.loaded / event.total);
        if (uploadPercent === 100) uploadStage = edit ? 'reading' : 'sent';
        renderUpload();
      };
      xhr.onload = () => {
        if (xhr.status >= 200 && xhr.status < 300 && (edit ? xhr.response?.key : xhr.response?.batch_id)) resolve(xhr.response);
        else reject(xhr.response || {error_code:'NETWORK_ERROR'});
      };
      xhr.onerror = xhr.ontimeout = () => reject({error_code:'NETWORK_ERROR'});
      xhr.onabort = () => reject({error_code:'UPLOAD_CANCELLED'});
      xhr.send(data);
    });
  }
  async function start(edit) {
    if (busy) return;
    if (!file) { showError({error_code:'INVALID_UPLOAD'}); $('video-file').focus(); return; }
    showError(null);
    busy = $('extract-submit').disabled = $('extract-editor').disabled = $('video-file').disabled = true;
    try {
      if (edit) {
        inspected ||= await upload(true);
        uploadStage = '';
      } else {
        queued(inspected ? await post({key: inspected.key, audio_format: format()}) : await upload(false));
      }
    } catch (error) {
      uploadStage = '';
      showError(error);
      return;
    } finally {
      xhr = null;
      busy = $('extract-submit').disabled = $('extract-editor').disabled = $('video-file').disabled = false;
      $('upload-cancel').hidden = true;
      renderUpload();
    }
    if (edit) { $('extract-editor').focus(); editor(); }
  }
  $('extract-form').addEventListener('submit', e => { e.preventDefault(); start(false); });
  $('extract-editor').onclick = () => start(true);
  $('upload-cancel').addEventListener('click', () => xhr?.abort());
  $('extract-history').addEventListener('change', e => selectBatch(e.target.value));
  $('refresh-history').addEventListener('click', () => { refreshHistory(); if (batchId) { clearTimeout(timer); generation += 1; failures = 0; poll(generation); } });
  $('extract-tasks').addEventListener('click', async event => {
    const button = event.target.closest('button[data-action]'); if (!button || button.disabled) return;
    button.disabled = true; const requested = batchId;
    try { await request(`/api/batch/${encodeURIComponent(requested)}/task/${encodeURIComponent(button.dataset.task)}/${button.dataset.action}`, {method:'POST'}); if (requested === batchId) { clearTimeout(timer); generation += 1; failures = 0; poll(generation); } }
    catch (error) { showError(error); } finally { button.disabled = false; }
  });
  document.addEventListener('gtd:languagechange', () => { renderFile(); renderUpload(); renderHistory(); renderTasks(); showError(currentError); });
  try { batchId = localStorage.getItem(KEY) || ''; } catch (_) {}
  renderFile(); renderTasks(); refreshHistory(); if (batchId) poll(generation);
})();
