"""Exercise the desktop UI against the same invoke contract as the native host."""

from mimetypes import guess_type
import json
import os
from pathlib import Path
import re
import unittest
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright


UI = Path(__file__).resolve().parents[2] / "desktop" / "ui"
CSP = json.loads((UI.parent / "src-tauri" / "tauri.conf.json").read_text(encoding="utf-8"))["app"]["security"]["csp"]
# Keep transport boundaries observable without depending on private Rust state.
MEDIA_SAMPLE = r"""
window.mediaSample = () => {
  const canvas = document.createElement('canvas');
  canvas.width = 640;
  canvas.height = 360;
  const ctx = canvas.getContext('2d');
  const sky = ctx.createLinearGradient(0,0,0,255);
  sky.addColorStop(0,'#88bbc5'); sky.addColorStop(1,'#ffe0b5');
  ctx.fillStyle = sky; ctx.fillRect(0,0,640,360);
  ctx.fillStyle = '#fff4ca'; ctx.beginPath(); ctx.arc(354,148,48,0,Math.PI*2); ctx.fill();
  for (const [i, fill] of ['#729899','#406e77','#244753'].entries()) {
    ctx.fillStyle = fill; ctx.beginPath(); ctx.moveTo(0,256);
    for (let x=0; x<=640; x+=8) ctx.lineTo(x,145+32*i+48*Math.sin(x/74+i)+12*Math.cos(x/32-i));
    ctx.lineTo(640,256); ctx.fill();
  }
  ctx.fillStyle = '#518791'; ctx.fillRect(0,256,640,104);
  return {stamp:'fixture', key:'preview', width:1920, height:1080, duration:98.25, fps:30,
          bytes:80783240, codec:'h264', rates:{small:[2100,.00135], balanced:[3670,.0024], high:[5380,.0042]},
          frame:canvas.toDataURL('image/jpeg'), tracks:[
            {codec:'aac', channels:2, language:'eng', title:'English', default:true},
            {codec:'opus', channels:2, language:'zho', title:'普通话'},
            {codec:'aac', channels:6, title:'Field recording'}]};
};
"""

BRIDGE = MEDIA_SAMPLE + r"""
(() => {
  const settings = {
    download_dir: '', default_download_dir: '/media/GTD', data_dir: '/data/GTD',
    theme: 'dark', language: 'en', cookies: {youtube: false},
  };
  let created = false;
  let extracted = false;
  let failed = false;
  window.calls = [];
  window.__TAURI__ = {app: {getVersion: async () => '9.8.7'}, core: {invoke: async (command, args) => {
    window.calls.push({command, args});
    if (command === 'renderer_ready') return null;
    if (command === 'pick_path') {
      return {folder: '/media/新的目录', video: '/Users/GTD/input 片.mp4', cookie: window.nextCookie === undefined ? '/Users/GTD/cookies.txt' : window.nextCookie}[args.kind];
    }
    if (command === 'reveal_path' || command === 'open_link') return null;
    switch (args.path) {
      case '/api/desktop/settings':
        Object.assign(settings, args.body);
        return structuredClone(settings);
      case '/api/desktop/cookie-check':
        return {checks: structuredClone((window.cookieChecks || []).filter(
          item => !args.body.platforms || args.body.platforms.includes(item.platform)))};
      case '/api/desktop/cookies':
        if (args.body.validate && window.rejectImport) return {rejected: window.rejectImport};
        if (String(args.body.path).includes('broken')) {
          throw JSON.stringify({error_code: 'INVALID_COOKIES', message: '需要 Netscape 格式 / Choose a Netscape cookies file.'});
        }
        settings.cookies[args.body.platform] = !!args.body.path;
        return structuredClone(settings);
      case '/api/capabilities':
        return {aria2c_available: true, default_download_dir: '/media/GTD'};
      case '/api/output-plan': {
        const {output_options: options, media_type, audio_format, entry_id, subtitle_options} = args.body;
        if (options.template?.includes('/')) throw JSON.stringify({
          error_code: 'INVALID_REQUEST', message: '模板不能包含路径 / Use a filename without paths.',
        });
        const sample = !entry_id;
        const variants = sample || media_type !== 'video' ? [] : [
          {resolution:'3840×2160', codec:'av1', quality:'2160p', fps:60, bytes:1264000000},
          {resolution:'1920×1080', codec:'h264', quality:'1080p', fps:30, bytes:324800000},
          {resolution:'1280×720', codec:'vp9', quality:'720p', fps:30, bytes:129600000},
        ];
        const allowed = variants.filter(v => !options.quality || parseInt(v.quality) <= parseInt(options.quality));
        const variant = allowed.find(v => v.codec === options.codec) || allowed[0];
        const fields = {index:entry_id === 'two' ? '002':'001', uploader:'Studio', title:sample ? 'Ocean Light' : 'Kyoto Walk',
                        quality:variant?.quality || '1080p', codec:'H.264', platform:'YouTube'};
        const ext = media_type === 'subtitle' ? 'srt' : media_type === 'audio' ? audio_format : subtitle_options?.subtitles ? 'mkv' : 'mp4';
        const filename = (options.template || '{title}').replace(/\{(\w+)\}/g, (_, k) => fields[k] || 'NA') + '.' + ext;
        return {sample, filename, variants, variant, unavailable:Boolean(variants.length && !variant),
                duration: sample ? null : 152.5,
                chapters: sample ? [] : [{title:'Opening',start:0,end:12.5},{title:'Garden walk',start:12.5,end:72.75}],
                languages: sample ? [] : [{code:'en',automatic:false},{code:'zh-hans',automatic:true}],
                codec_fallback:Boolean(variant && options.codec && variant.codec !== options.codec)};
      }
      case '/api/preview':
        if (window.previewResult) return structuredClone(window.previewResult);
        if (!args.body.inputs[0].includes('list=')) {
          return {preview_id: 'single', requires_selection: false, entries: [
            {id: 'solo', title: 'Solo clip', platform: 'youtube', position: 1, selectable: true},
          ]};
        }
        return {preview_id: 'preview', requires_selection: true, entries: [
          {id: 'one', title: '<img src="evil"> First item', platform: 'youtube', position: 1, selectable: true},
          {id: 'two', title: 'Second item', platform: 'bilibili', position: 2, selectable: true},
          {id: 'bad', title: 'Private item', platform: 'youtube', position: 3, selectable: false},
        ]};
      case '/api/download':
        created = true;
        return {batch_id: 'downloads', task_count: 1};
      case '/api/desktop/media':
        return window.mediaSample();
      case '/api/desktop/extract':
        extracted = true;
        return {batch_id: 'extract', task_count: 1};
      case '/api/batches':
        return {batches: [
          ...(extracted ? [{id: 'extract', created_at: 1840000000, total: 1, completed: 1, all_done: true, media_type: 'audio', audio_format: 'mp3'}] : []),
          ...(created ? [{id: 'downloads', created_at: 1800000000, total: 1, active: failed ? 0 : 1, cancelled: failed ? 1 : 0, all_done: failed, media_type: 'video'}] : []),
        ]};
      case '/api/batch/downloads':
        return {id: 'downloads', all_done: failed, tasks: [{
          id: 'task1', title: 'Sample video', url: 'https://example.test/testing', platform: 'youtube', media_type: 'video',
          status: failed ? 'cancelled' : 'running', can_cancel: !failed, can_retry: failed,
          progress: {percent_text: '36%', speed_text: '9 MiB/s', eta_text: '00:14'},
          attempts: [{number: 1, status: 'running', started_at: 1800000000, output_version: 1}],
        }]};
      case '/api/batch/extract':
        return {id: 'extract', all_done: true, tasks: [{
          id: 'local1', title: 'Local sample', platform: 'local', media_type: 'audio', status: 'completed',
          result: {filepath: '/media/GTD/extracted.mp3', format: 'MP3', local_extraction: true},
          can_redownload: true,
        }]};
      case '/api/desktop/batch-action':
        failed = args.body.action === 'cancel';
        return {succeeded: args.body.tasks.length, errors: []};
    }
    throw new Error(args.path);
  }}};
})();
"""

CATALOG_BRIDGE = BRIDGE + r"""
(() => {
  const original = window.__TAURI__.core.invoke;
  const profile = {name:'Studio', media_type:'video', download_dir:'/media/Studio', output_options:{quality:'1080p', codec:'h264', organize:'author'}};
  const now = Math.floor(Date.now()/1000);
  const feed = {id:'coast', url:'https://www.youtube.com/@studio/videos', title:'Coastal Studio', profile, enabled:true,
    initialized:true, checked:now - 300, due:now + 3300, interval:60, pending:[
      {url:'https://youtu.be/aaaaaaaaaaa',title:'01  Sunrise over the bay · 4K'},
      {url:'https://youtu.be/bbbbbbbbbbb',title:'02  Walking the harbour · 海边散步'},
      {url:'https://youtu.be/ccccccccccc',title:'03  Reflections in the water • ' + 'Islands / '.repeat(14)}]};
  const channel = {id:'field', title:'山与海之间 · 行走笔记', url:'https://space.bilibili.com/123/video',
    interval:360, auto:true, pending:[], profile:{...profile, media_type:'subtitle', output_options:{language:'en'}}};
  let feeds = [feed, {...feed,...channel, error:'RATE_LIMITED'},
               {...feed, id:'city', title:'City soundscapes', enabled:false, pending:[]}];
  let files = [
    ['a','Morning tide.en.srt','subtitle',1207,'youtube','Coastal Studio'],
    ['b','Walking the harbour.mp4','video',96982213,'youtube','Coastal Studio'],
    ['c','遥远的星空 · 第一集.zh.srt','subtitle',701,'bilibili','观星笔记'],
    ['d','City soundscapes 01.wav','audio',1392983,'local',''],
    ['e','Reflections in the water • ' + 'Islands – '.repeat(14) + '.mp4','video',null,'youtube','Coastal Studio'],
  ].map(([id,name,media_type,bytes,platform,uploader],i)=>({id,name,media_type,bytes,platform,uploader,
    path:'/Volumes/Archive/Field recordings/旅行素材/Recordings/'+name,created:now-60*i,favorite:i===1,
    url:platform==='youtube' ? 'https://www.youtube.com/watch?v='+id.repeat(11) : ''}));
  window.__TAURI__.core.invoke = async (command,args) => {
    if (args?.path === '/api/desktop/settings') return {presets:[profile], ...await original(command,args)};
    if (args?.path === '/api/batches') return {...await original(command,args),
      feeds:{revision:1, pending:window.emptyCatalog ? 0 : feeds.reduce((n,i)=>n+i.pending.length,0)}};
    if (!['/api/desktop/subscriptions','/api/desktop/library'].includes(args?.path)) return original(command,args);
    window.calls.push({command,args});
    const body = args.body || {}, {id,action,urls} = body;
    if (args.path.endsWith('library')) {
      if (action === 'forget') files = files.filter(item=>item.id!==id);
      else if (action) files.find(item=>item.id===id).favorite = action==='favorite';
      return {items:structuredClone(window.emptyCatalog ? [] : files)};
    }
    if (action==='add') {
      if (!body.url.startsWith('https://')) throw new Error('Invalid URL');
      feeds.push({...feed,...body,title:body.url,id:'new',pending:[]});
    }
    const item = feeds.find(item=>item.id===id);
    if (action==='remove') feeds = feeds.filter(item=>item.id!==id);
    if (action==='edit') Object.assign(item,body);
    if (action==='resume' || action==='pause') item.enabled=action==='resume';
    if (urls) item.pending=item.pending.filter(entry=>!urls.includes(entry.url));
    return {items:structuredClone(window.emptyCatalog ? [] : feeds),queued:action==='download' ? urls.length : 0};
  };
})();
"""

# A running batch with every task state plus an older finished batch, for list and batch views.
RICH_BRIDGE = r"""
(() => {
  const now = Math.floor(Date.now() / 1000);
  const auth = {error_code: 'AUTH_REQUIRED', message: '需要登录', suggestion: '请导入 Cookie', retryable: true};
  const live = {id: 'live', created_at: now - 600, media_type: 'video', download_dir: '/media/GTD', tasks: [
    {id: 'run', title: 'Running clip', platform: 'youtube', url: 'https://youtube.test/run', media_type: 'video', position: 1,
     status: 'running', can_cancel: true, progress: {percent_text: '42.0%', speed_text: '5.00 MB/s', eta_text: '00:20', speed_mbps: 5},
     attempts: [{number: 1, status: 'running', started_at: now - 60}]},
    {id: 'wait', title: 'Waiting clip', platform: 'bilibili', url: 'https://bilibili.test/wait', media_type: 'video', position: 2,
     status: 'queued', can_cancel: true, attempts: []},
    {id: 'lock', title: 'Locked clip', platform: 'youtube', url: 'https://youtube.test/lock', media_type: 'video', position: 3,
     status: 'failed', can_retry: true, error: auth,
     attempts: [{number: 1, status: 'failed', started_at: now - 300, finished_at: now - 290, error: auth}]},
    {id: 'done', title: 'Finished clip', platform: 'youtube', url: 'https://youtube.test/done', media_type: 'video', position: 4,
     status: 'completed', can_redownload: true, result: {filepath: '/media/GTD/Finished clip.mp4', format: 'MP4', filesize: '10 MB', vcodec: '未知', fps: 30},
     attempts: [{number: 1, status: 'completed', started_at: now - 500, finished_at: now - 380}]},
  ]};
  const rate = {error_code: 'RATE_LIMITED', message: '请求过多', suggestion: '稍后重试', retryable: true};
  const old = {id: 'old', created_at: now - 86400 * 3, media_type: 'audio', audio_format: 'flac', download_dir: '/media/Music', tasks: [
    {id: 'kyoto', title: 'Kyoto walk', platform: 'youtube', url: 'https://youtube.test/kyoto', media_type: 'audio', position: 1,
     status: 'completed', can_redownload: true, result: {filepath: '/media/Music/Kyoto walk.flac', format: 'FLAC'}, attempts: []},
    {id: 'busy', title: 'Rate limited song', platform: 'youtube', url: 'https://youtube.test/busy', media_type: 'audio', position: 2,
     status: 'failed', can_retry: true, error: rate, attempts: [{number: 1, status: 'failed', started_at: now - 86400 * 3, finished_at: now - 86400 * 3 + 5}]},
  ]};
  const batches = [live, old];
  const summary = batch => {
    const count = status => batch.tasks.filter(task => status.includes(task.status)).length;
    const {tasks, ...rest} = batch;
    return {...rest, total: tasks.length, active: count(['running']), queued: count(['queued']), completed: count(['completed']),
      paused: count(['paused']), recoverable: tasks.filter(t => t.can_resume).length,
      failed: count(['failed']), cancelled: count(['cancelled']), all_done: !count(['running', 'queued'])};
  };
  window.calls = [];
  window.__TAURI__ = {core: {invoke: async (command, args) => {
    window.calls.push({command, args});
    if (command !== 'api') return null;
    if (args.path === '/api/desktop/settings') {
      return {download_dir: '', default_download_dir: '/media/GTD', theme: 'dark', language: 'en', cookies: {youtube: true}};
    }
    if (args.path === '/api/desktop/cookie-check') return {checks: structuredClone(window.cookieChecks || [])};
    if (args.path === '/api/capabilities') return {aria2c_available: false, default_download_dir: '/media/GTD'};
    if (args.path === '/api/batches') return {batches: batches.map(summary)};
    if (args.path.startsWith('/api/batch/')) {
      const batch = batches.find(item => item.id === args.path.split('/')[3]);
      if (args.path.endsWith('/move')) {
        const tasks = batch.tasks;
        const [item] = tasks.splice(tasks.findIndex(t => t.id === args.path.split('/')[5]), 1);
        tasks.splice(tasks.findIndex(t => t.id === args.body.target) + Number(args.body.after), 0, item);
        tasks.forEach((task, i) => task.queue_order = i + 1);
      }
      return {...summary(batch), tasks: structuredClone(batch.tasks)};
    }
    if (args.path === '/api/desktop/batch-action') {
      for (const ref of args.body.tasks) {
        const task = batches.find(item => item.id === ref.batch_id).tasks.find(item => item.id === ref.task_id);
        const pause = args.body.action === 'pause';
        Object.assign(task, {status: pause ? 'paused' : 'queued', error: null, can_retry: false, can_cancel: true,
                            can_resume:pause, can_pause:!pause, can_move:true});
      }
      return {succeeded: args.body.tasks.length, errors: []};
    }
    throw new Error(args.path);
  }}};
})();
"""


RECOVERY_BRIDGE = RICH_BRIDGE.replace("const batches = [live, old];", """
  const [running, queued] = live.tasks;
  running.can_pause = true;
  Object.assign(queued, {can_pause:true, can_move:true});
  const paused = {...queued, status:'paused', can_pause:false, can_resume:true};
  live.tasks = [running, queued, {...queued,id:'next',title:'Evening walk'},
    {...paused,id:'stopped',title:'A day in the hills',status:'failed',can_retry:true,error:{error_code:'INTERRUPTED'}},
    {...paused,id:'paused',title:'Lakeside garden'}];
  live.tasks.forEach((task,i) => task.queue_order = i + 1);
  const batches = [live];
""")


BULK_BRIDGE = RICH_BRIDGE.replace("const batches = [live, old];", """
  live.tasks = Array.from({length: 81}, (_, i) => ({
    ...live.tasks[2], id: 'fail' + i, title: 'Bulk ' + i, position: i + 1,
  }));
  const batches = [live, old];
""")


MIXED_PREVIEW = dict(preview_id="mix", requires_selection=True, retry_input_indices=[2], entries=[
    dict(id="new", title="Studio visit · Episode 01", platform="youtube", position=1, selectable=True),
    dict(id="fail", error_code="NETWORK_TIMEOUT", unavailable_reason="网络连接源站超时",
         platform="youtube", position=2, input_index=2, selectable=False),
    dict(id="same", title="Studio visit · Episode 01", platform="youtube", position=3,
         duplicate="repeated", selectable=True),
    dict(id="saved", title="傍晚的山城 · 暮色与灯火", platform="bilibili", position=4,
         duplicate="saved", selectable=True),
    dict(id="busy", title="Mountain path", platform="instagram", position=5,
         duplicate="active", selectable=False),
    dict(id="missing", title="City soundscape · 4K", platform="bilibili", position=6,
         duplicate="missing", selectable=True),
])

SUPPORT_BRIDGE = r"""
(() => {
  const original = window.__TAURI__.core.invoke;
  window.__TAURI__.core.invoke = async (command, args) => {
    if (!['/api/desktop/updates', '/api/desktop/diagnostics'].includes(args?.path)) return original(command, args);
    window.calls.push({command, args});
    if (window.supportFailure) throw new Error('secret=do-not-print');
    if (args.path.endsWith('/updates')) return window.releases || {
      app: {current: '0.3.0', latest: 'v0.3.1', status: 'available'},
      engine: {current: '2026.12.12', latest: '2026.12.12', status: 'current'},
    };
    return {current: '0.3.0', platform: 'private', system: 'Darwin', release: '15.7', machine: 'arm64',
      tools: {ffmpeg:'8.1.3', ffprobe:'8.1.3', node:'24.22.3', aria2c:'1.37.0'},
      python: '3.13.9', engine: '2026.12.12', ejs: '0.9.0', folder: {status: 'writable', free_mib: 124812},
      task: args.body.task_id ? {platform:'youtube', media_type:'video', error_code:'AUTH_REQUIRED', attempts:2,
        title:'secret', url:'https://example.org', path:'/media/private', message:'Cookie: do-not-print'} : null};
  };
})();
"""


class DesktopWorkspaceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        playwright = sync_playwright().start()
        cls.addClassCleanup(playwright.stop)
        cls.browser = playwright.chromium.launch(executable_path=os.environ.get("GTD_TEST_CHROMIUM"))
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        self.page = self.open(BRIDGE)

    def open(self, bridge, viewport=None):
        page = self.browser.new_page(viewport=viewport or {"width": 1160, "height": 760})
        self.addCleanup(page.close)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        self.addCleanup(lambda: self.assertEqual(errors, []))
        page.route("https://gtd.test/**", self.serve_asset)
        page.add_init_script(bridge)
        page.goto("https://gtd.test")
        return page

    @staticmethod
    def serve_asset(route):
        name = urlsplit(route.request.url).path.rsplit("/", 1)[-1] or "index.html"
        asset = UI / name
        if name == ".." or not asset.is_file():
            route.fulfill(status=404)
            return
        mime = "text/javascript" if asset.suffix == ".js" else guess_type(name)[0]
        route.fulfill(body=asset.read_bytes(), content_type=mime, headers={"Content-Security-Policy": CSP})

    def call_body(self, path, page=None):
        return (page or self.page).evaluate("(path) => window.calls.findLast(call => call.args.path === path).args.body", path)

    def test_subscription_workflow_preserves_saved_profile_and_review_choices(self):
        page = self.open(CATALOG_BRIDGE, {"width": 680, "height": 550})
        page.click("[data-view=subscriptions]")
        page.click("#add-feed")
        expect(page.locator("#feed-auto")).not_to_be_checked()
        expect(page.locator("#feed-organize")).to_have_value("collection")
        page.fill("#feed-url", "bad")
        page.click("#feed-save")
        expect(page.locator("#feed-notice")).to_be_visible()
        page.fill("#feed-url", "https://www.youtube.com/@FieldNotes")
        page.select_option("#feed-profile", label="Studio")
        expect(page.locator("#feed-organize")).to_have_value("author")
        expect(page.locator("#feed-folder")).to_have_value("/media/Studio")
        page.click("#feed-browse")
        page.select_option("#feed-interval", "360")
        page.check("#feed-auto")
        page.click("#feed-save")
        expect(page.locator("#feed-dialog")).to_be_hidden()
        url = "/api/desktop/subscriptions"
        body = self.call_body(url, page)
        self.assertEqual((body["action"], body["auto"], body["interval"]), ("add", True, 360))
        self.assertEqual(body["profile"]["download_dir"], "/media/新的目录")
        self.assertEqual(body["profile"]["output_options"], {"quality":"1080p","codec":"h264","organize":"author"})
        page.click('[data-key=new] .catalog-tools button:last-child')
        page.get_by_role("menuitem", name="Edit subscription").click()
        expect(page.locator("#feed-url")).to_have_attribute("readonly", "")
        expect(page.locator("#feed-folder")).to_have_value("/media/新的目录")
        page.uncheck("#feed-auto")
        page.click("#feed-save")
        expect(page.locator("#feed-dialog")).to_be_hidden()
        self.assertEqual(self.call_body(url, page)["profile"], body["profile"])
        page.locator(".feed-review summary").click()
        page.locator(".feed-choices input").nth(1).check()
        page.click('[data-key=coast] button[aria-label^="Pause"]')
        expect(page.locator('[data-key=coast] button[aria-label^="Resume"]')).to_be_visible()
        page.click(".feed-review .primary")
        self.assertEqual(self.call_body(url, page)["urls"], ["https://youtu.be/bbbbbbbbbbb"])
        page.click(".feed-review .ghost")
        page.click(".feed-review .secondary")
        expect(page.locator(".feed-review")).to_have_count(0)
        page.click('[data-key=new] .catalog-tools button:last-child')
        page.get_by_role("menuitem", name="Unsubscribe").click()
        page.click("#remove-item")
        expect(page.locator("[data-key=new]")).to_have_count(0)

    def test_library_filter_favorite_missing_and_confirm_remove(self):
        page = self.open(CATALOG_BRIDGE, {"width":390, "height":844})
        page.click("[data-view=library]")
        rows = page.locator("#media-list article")
        expect(rows).to_have_count(5)
        expect(rows.first).to_contain_text("1.18 KiB")
        page.select_option("#library-kind", "subtitle")
        expect(rows).to_have_count(2)
        expect(rows.last).to_contain_text("701 B")
        page.fill("#library-search", "coastal")
        expect(page.locator("#library-summary")).to_have_text("1 file · 1.18 KiB")
        expect(rows).to_have_count(1)
        rows.first.locator(".catalog-copy").click()
        expect(rows.first.locator("code")).to_contain_text("旅行素材")
        rows.first.locator(".favorite").click()
        expect(rows.first.locator(".favorite")).to_have_attribute("aria-pressed", "true")
        page.fill("#library-search", "")
        page.select_option("#library-kind", "")
        page.select_option("#library-state", "favorites")
        page.select_option("#library-sort", "bySize")
        expect(rows).to_have_count(2)
        expect(rows.first).to_contain_text("harbour")
        page.select_option("#library-state", "notFound")
        expect(rows).to_have_count(1)
        expect(rows.first.locator(".catalog-tools button").nth(1)).to_be_disabled()
        for button in ("keep-item", "remove-item"):
            rows.first.locator(".catalog-tools button").last.click()
            page.get_by_role("menuitem", name="Remove from library").click()
            page.click("#" + button)
            expect(page.locator("#remove-dialog")).to_be_hidden()
        expect(rows).to_have_count(0)
        self.assertEqual(self.call_body("/api/desktop/library", page), {"action":"forget","id":"e"})

    def test_background_settings_shortcuts_and_phone_filters(self):
        page = self.open(CATALOG_BRIDGE + "Object.defineProperty(navigator,'platform',{value:'Win32'});",
                         {"width":390, "height":844})
        page.click("#scope-picker")
        page.get_by_role("menuitemradio", name="Completed").click()
        expect(page.locator("#downloads-title")).to_have_text("Completed")
        page.keyboard.press("Control+7")
        expect(page.locator("#view-subscriptions")).to_be_visible()
        page.keyboard.press("Control+8")
        page.keyboard.press("Control+f")
        expect(page.locator("#library-search")).to_be_focused()
        page.click("[data-view=settings]")
        expect(page.locator("#notifications")).to_be_hidden()
        page.check("#background")
        page.check("#notifications")
        self.assertEqual(self.call_body("/api/desktop/settings", page), {"notifications":True})
        page.uncheck("#background")
        expect(page.locator("#alerts-row")).to_be_hidden()

    def test_media_selector_never_wraps_at_common_window_sizes(self):
        page = self.page
        page.wait_for_selector("#status-dot[data-connection=ready]")
        for width in (1440, 1220, 1160, 980, 768, 680, 390):
            page.set_viewport_size({"width":width, "height":805})
            labels = page.locator("#composer-media label")
            self.assertEqual(labels.count(), 3)
            tops = labels.evaluate_all("items => items.map(n => n.getBoundingClientRect().top)")
            self.assertLessEqual(max(tops) - min(tops), 1, width)

    def test_inspect_chapter_and_clip_is_one_off(self):
        page = self.page
        page.fill("#composer-links", "https://youtube.test/day")
        page.click("#composer-output")
        page.click("#output-inspect")
        page.check('[data-part="clip"]')
        page.select_option('[data-part="chapter"]', "1")
        expect(page.locator('[data-part="start"]')).to_have_value("00:12.5")
        expect(page.locator('[data-part="end"]')).to_have_value("01:12.75")
        page.click("#output-apply")
        expect(page.locator("#clear-clip")).to_be_visible()
        page.click("#composer-submit")
        expect(page.locator("#composer-links")).to_have_value("")
        body = self.call_body("/api/download")
        self.assertEqual(body["output_options"], {"start": "00:12.5", "end": "01:12.75"})
        self.assertEqual(body["speed_mode"], "standard")
        expect(page.locator("#clear-clip")).to_be_hidden()

    def test_subtitle_only_language_pair(self):
        page = self.page
        page.set_viewport_size({"width": 680, "height": 550})
        page.fill("#composer-links", "https://youtube.test/day")
        page.click('#composer-media label:has([value="subtitle"])')
        page.click("#composer-output")
        page.click("#output-inspect")
        expect(page.locator('[data-part="language"] option')).to_have_count(3)
        expect(page.locator('[data-part="secondary"]')).to_be_disabled()
        page.select_option('[data-part="language"]', "en")
        page.select_option('[data-part="secondary"]', "zh-hans")
        expect(page.locator("#template-example")).to_contain_text(".srt")
        page.click("#output-apply")
        page.click("#composer-submit")
        expect(page.locator("#composer-links")).to_have_value("")
        for path in ("/api/preview", "/api/download"):
            body = self.call_body(path)
            self.assertEqual(body["media_type"], "subtitle")
            self.assertEqual(body["output_options"], {"language":"en", "secondary":"zh-hans"})
            self.assertNotIn("subtitle_options", body)

    def test_recovery_reorder_and_batch_actions(self):
        page = self.open(RECOVERY_BRIDGE)
        rows = page.locator('#downloads-list .task-main[draggable="true"]')
        expect(rows).to_have_count(4)
        expect(rows.first).to_contain_text("Waiting clip")
        rows.first.press("Alt+ArrowDown")
        expect(rows.first).to_contain_text("Evening walk")
        self.assertEqual(self.call_body("/api/batch/live/task/wait/move", page), {"target":"next", "after":True})
        # The DOM order changes before the two rows finish sliding past each other.
        rows.nth(1).evaluate("el => Promise.all(el.closest('.task-row').getAnimations().map(a => a.finished))")
        rows.nth(1).drag_to(rows.first, target_position={"x": 35, "y": 3})
        expect(rows.first).to_contain_text("Waiting clip")
        self.assertEqual(self.call_body("/api/batch/live/task/wait/move", page), {"target":"next", "after":False})
        page.get_by_role("button", name="Pause all", exact=True).click()
        expect(rows).to_have_count(5)
        self.assertEqual(self.call_body("/api/desktop/batch-action", page)["action"], "pause")
        self.assertFalse(page.evaluate("window.calls.some(c => c.args?.path === '/api/desktop/cookie-check')"))
        page.get_by_role("button", name="Resume all", exact=True).click()
        expect(page.get_by_role("button", name="Resume all", exact=True)).to_have_count(0)
        body = self.call_body("/api/desktop/batch-action", page)
        self.assertEqual(body["action"], "resume")
        self.assertEqual([row["task_id"] for row in body["tasks"]], ["run", "wait", "next", "stopped", "paused"])

    def test_output_inspect_apply_and_submit_with_cookie_gate(self):
        page = self.page
        page.set_viewport_size({"width": 680, "height": 550})
        page.evaluate("window.cookieChecks = [{platform:'youtube',status:'missing'}]")
        page.fill("#composer-links", "https://youtube.test/clip")
        page.click("#composer-output")
        expect(page.locator("#template-example")).to_contain_text("Ocean Light.mp4")
        page.click("#output-inspect")
        page.locator("#cookie-check .primary").click()
        expect(page.locator("#output-estimate")).to_contain_text("3840×2160")
        page.click("#output-variants summary")
        page.click('[data-format="1080p-h264"]')
        expect(page.locator('[data-format="1080p-h264"]')).to_have_attribute("aria-pressed", "true")
        expect(page.locator("#output-quality")).to_have_value("1080p")
        expect(page.locator("#output-codec")).to_have_value("h264")
        page.click("#output-variants summary")
        page.fill("#output-template", "../{title}")
        expect(page.locator("#output-error")).to_be_visible()
        expect(page.locator("#output-apply")).to_be_disabled()
        page.select_option('[data-part="organize"]', "author")
        page.fill("#output-template", "{index} {title} ")
        page.click('[data-token="quality"]')
        expect(page.locator("#template-example")).to_contain_text("001 Kyoto Walk 1080p.mp4")
        page.click("#output-more summary")
        page.check("#output-subtitles")
        page.check("#output-automatic")
        page.click("#output-choose")
        expect(page.locator("#template-example")).to_contain_text(".mkv")
        page.click("#preset-new")
        page.fill("#preset-name", "Archive")
        page.click("#preset-save")
        expect(page.locator("#preset-status")).to_contain_text("saved")
        item, = self.call_body("/api/desktop/settings")["presets"]
        self.assertNotIn("youtube.test", str(item))
        self.assertEqual(item["output_options"], {"quality": "1080p", "codec": "h264", "template": "{index} {title} {quality}", "organize": "author"})
        page.click("#output-reset")
        expect(page.locator("#output-quality")).to_have_value("best")
        page.select_option("#output-preset", "Archive")
        page.click("#output-apply")
        expect(page.locator("#composer-output")).to_be_focused()
        expect(page.locator("#composer-output")).to_contain_text("1080p · H.264")
        page.click("#composer-submit")
        expect(page.locator("#composer-links")).to_have_value("")
        payload = self.call_body("/api/download")
        self.assertEqual(payload["output_options"], item["output_options"])
        self.assertEqual(payload["download_dir"], "/media/新的目录")
        self.assertTrue(payload["subtitle_options"]["automatic"])
        self.assertEqual(self.call_body("/api/preview")["reuse_preview_id"], "single")

    def test_output_long_preset_and_minimum_layout(self):
        page = self.page
        page.set_viewport_size({"width": 390, "height": 844})
        page.click("#composer-output")
        page.click("#preset-new")
        name = "文档资料" * 10
        page.fill("#preset-name", name)
        page.click("#preset-save")
        expect(page.locator("#output-preset")).to_have_value(name)
        self.assertGreaterEqual(page.locator("#output-preset").bounding_box()["height"], 34)
        page.click("#preset-edit")
        self.assertTrue(page.locator("#output-dialog .output-body").evaluate(
            "el => el.scrollWidth <= el.clientWidth + 2"))
        page.click("#preset-cancel")
        page.keyboard.press("Escape")
        expect(page.locator("#output-dialog")).not_to_be_visible()
        page.set_viewport_size({"width": 680, "height": 550})
        for left, right in (("media", "output"), ("tracks", "turbo")):
            boxes = [page.locator(f"#composer-{control}").bounding_box()
                     for control in (left, right)]
            self.assertAlmostEqual(boxes[0]["y"], boxes[1]["y"], delta=3)

    def test_output_preset_rename_delete_and_cancel_preserve_input(self):
        page = self.page
        page.fill("#composer-links", "https://youtube.test/watch?list=demo")
        page.click("#composer-output")
        page.click("#output-inspect")
        page.select_option("#output-source", "two")
        page.select_option("#output-quality", "360p")
        expect(page.locator("#output-estimate")).to_contain_text("Raise the quality limit")
        page.select_option("#output-quality", "720p")
        page.select_option("#output-codec", "h264")
        expect(page.locator("#output-estimate")).to_contain_text("Preferred codec unavailable")
        page.select_option("#output-format", "mp3")
        page.fill("#output-template", "{index} {title}")
        expect(page.locator("#template-example")).to_contain_text("002 Kyoto Walk.mp3")
        page.click("#preset-new")
        page.fill("#preset-name", "Audio")
        page.press("#preset-name", "Enter")
        expect(page.locator("#output-preset")).to_have_value("Audio")
        item, = self.call_body("/api/desktop/settings")["presets"]
        self.assertEqual(item["output_options"], {"template": "{index} {title}"})
        page.click("#preset-new")
        page.fill("#preset-name", "audio")
        page.click("#preset-save")
        expect(page.locator("#preset-status")).to_contain_text("unique name")
        page.click("#preset-cancel")
        page.click("#preset-edit")
        page.fill("#preset-name", "Music")
        page.click("#preset-save")
        expect(page.locator("#output-preset")).to_have_value("Music")
        page.click("#preset-edit")
        page.click("#preset-delete")
        expect(page.locator("#preset-delete")).to_contain_text("Confirm")
        page.click("#preset-delete")
        expect(page.locator("#preset-status")).to_contain_text("removed")
        self.assertEqual(self.call_body("/api/desktop/settings")["presets"], [])
        page.keyboard.press("Escape")
        expect(page.locator("#composer-output")).to_be_focused()
        expect(page.locator("#composer-output")).to_contain_text("Quality & clips")
        expect(page.locator("#composer-links")).to_have_value("https://youtube.test/watch?list=demo")
        self.assertFalse(page.evaluate("window.calls.some(c => c.args.path === '/api/download')"))

    def test_mixed_preview_skips_duplicates_retains_failure_and_allows_override(self):
        page = self.page
        page.evaluate("result => {window.previewResult = result}", MIXED_PREVIEW)
        field = page.locator("#composer-links")
        links = ["https://youtu.be/clip" + str(n) for n in range(6)]
        field.fill("\n\n".join(links))
        page.locator("#composer-submit").click()
        entries = page.locator("#collection-list input")
        expect(entries).to_have_count(6)
        self.assertEqual(entries.evaluate_all("items => items.filter(i => i.checked).map(i => i.value)"), ["new", "missing"])
        for index in [1, 4]:
            expect(entries.nth(index)).to_be_disabled()
        expect(page.locator("#collection-meta")).to_contain_text("stay in the input box")
        expect(page.locator("#collection-list")).to_contain_text("timed out")
        entries.nth(3).check()
        page.locator("#submit-collection").click()
        expect(field).to_have_value(links[1])
        self.assertEqual(self.call_body("/api/download")["selected_entry_ids"], ["new", "saved", "missing"])
        page.evaluate("() => {window.previewResult = null}")
        page.locator("#composer-submit").click()
        expect(field).to_have_value("")
        self.assertEqual(self.call_body("/api/preview"), {"inputs": [links[1]]})

    def test_all_failed_preview_focus_cancel_and_saved_only(self):
        page = self.page
        field = page.locator("#composer-links")
        field.fill("one\ntwo")
        for index in (1, 3):
            response = dict(MIXED_PREVIEW, entries=[MIXED_PREVIEW["entries"][index]])
            page.evaluate("result => {window.previewResult = result}", response)
            page.locator("#composer-submit").click()
            expect(page.locator("#submit-collection")).to_be_disabled()
            expect(page.locator("#back-collection" if index == 1 else "#collection-list input")).to_be_focused()
            page.keyboard.press("Escape")
            expect(page.locator("#collection")).not_to_be_visible()
            expect(field).to_have_value("one\ntwo")
        self.assertFalse(page.evaluate("calls.some(c => c.args.path === '/api/download')"))

    def test_minimum_window_keeps_mixed_preview_controls_visible(self):
        page = self.open(BRIDGE, {"width": 680, "height": 550})
        response = dict(MIXED_PREVIEW, title="旅行 · Field recordings " * 60, truncated=True)
        page.evaluate("result => {window.previewResult = result}", response)
        page.locator("#composer-links").fill("demo")
        page.locator("#composer-submit").click()
        expect(page.locator("#submit-collection")).to_be_focused()
        self.assertTrue(page.locator("#collection").evaluate("el => el.scrollHeight <= el.clientHeight + 1"))
        expect(page.locator("#collection-title")).to_have_attribute("title", response["title"])
        for control in ("#close-collection", "#submit-collection"):
            expect(page.locator(control)).to_be_in_viewport(ratio=1)

    def test_private_task_diagnostics_clipboard_and_return_focus(self):
        page = self.open(RICH_BRIDGE + SUPPORT_BRIDGE, {"width": 680, "height": 550})
        page.evaluate("Object.defineProperty(navigator, 'clipboard', {value:{writeText:async text=>{window.clip=text}}})")
        page.get_by_role("button", name=re.compile("^Locked clip")).click()
        opener = page.locator('[data-focus-key="diagnose"]:visible')
        opener.focus()
        opener.press("Enter")
        expect(page.locator("#support-title")).to_be_focused()
        expect(page.locator("#support-body")).to_contain_text("AUTH_REQUIRED")
        self.assertEqual(self.call_body("/api/desktop/diagnostics", page), {"batch_id": "live", "task_id": "lock"})
        page.locator("#copy-report").click()
        expect(page.locator("#support-status")).to_have_text("Report copied.")
        report = page.evaluate("clip")
        for value in ("AUTH_REQUIRED", "YouTube", "FFmpeg", "8.1.3", "Writable"):
            self.assertIn(value, report)
        for value in ("Cookie", "secret", "private", "https://", "do-not-print", "Locked clip", "/media/"):
            self.assertNotIn(value, report)
        page.keyboard.press("Escape")
        expect(opener).to_be_focused()
        self.assertFalse(page.evaluate("calls.some(c => c.args.path === '/api/desktop/updates')"))

    def test_explicit_update_check_safe_link_partial_failure_and_retry(self):
        page = self.open(BRIDGE + SUPPORT_BRIDGE, {"width": 390, "height": 844})
        page.locator('.sidebar button[data-view="settings"]').click()
        self.assertFalse(page.evaluate("calls.some(c => c.args.path === '/api/desktop/updates')"))
        page.locator("#check-updates").click()
        expect(page.locator("#support-body")).to_contain_text("Up to date")
        self.assertEqual(self.call_body("/api/desktop/updates", page), {})
        page.locator("#support-body button").click()
        self.assertEqual(page.evaluate("calls.findLast(c=>c.command==='open_link').args.url"),
                         "https://github.com/MarkYang44/GTD/releases/tag/v0.3.1")
        page.evaluate("""window.releases = {app:{current:'0.3.0',status:'limited'},
                     engine:{current:'2026.11.23',latest:'javascript:evil',status:'available'}}""")
        page.locator("#support-retry").click()
        expect(page.locator("#support-body")).to_contain_text("rate limit")
        expect(page.locator("#support-body button")).to_have_count(0)
        page.locator("#close-support").click()
        page.evaluate("window.supportFailure = true")
        page.locator("#run-diagnostics").click()
        expect(page.locator("#support-body")).to_contain_text("Reconnect")
        expect(page.locator("#support")).not_to_contain_text("secret")
        expect(page.locator("#copy-report")).to_be_hidden()
        page.evaluate("window.supportFailure = false")
        page.locator("#support-retry").click()
        expect(page.locator(".report-list")).to_contain_text("Default output folder")
        expect(page.locator("#copy-report")).to_be_visible()

    def test_regression_retry_uses_current_search_even_when_count_is_unchanged(self):
        page = self.open(RICH_BRIDGE)
        titles = page.locator("#downloads-list .task-title")
        expect(titles).to_have_count(6)
        for query, title in (("Locked", "Locked clip"), ("Rate limited", "Rate limited song")):
            page.locator("#downloads-search").fill(query)
            expect(titles).to_have_text([title])
        page.get_by_role("button", name="Retry all (1)").click()
        expect(page.get_by_text("Retrying 1 task.")).to_be_visible()
        self.assertEqual(self.call_body("/api/desktop/batch-action", page), {
            "action": "retry", "tasks": [{"batch_id": "old", "task_id": "busy"}],
        })

    def test_regression_dismiss_all_and_selected_can_be_undone(self):
        page = self.open(RICH_BRIDGE)
        page.locator("#nav-attention").click()
        titles = page.locator("#downloads-list .task-title")
        expect(titles).to_have_count(2)
        page.get_by_role("checkbox", name="Select Locked clip").check(force=True)
        page.get_by_role("button", name="Dismiss (1)").click()
        expect(titles).to_have_text(["Rate limited song"])
        expect(page.locator("#downloads-selection")).to_be_hidden()
        page.get_by_role("button", name="Undo").click()
        expect(titles).to_have_count(2)
        expect(page.get_by_role("button", name="Undo")).to_have_count(0)
        page.get_by_role("button", name="Dismiss all").click()
        expect(titles).to_have_count(0)
        page.get_by_role("button", name="Undo").click()
        expect(titles).to_have_count(2)

    def test_regression_select_all_includes_unrendered_matches_only(self):
        page = self.open(BULK_BRIDGE)
        page.locator("#downloads-search").fill("Bulk")
        tasks = page.locator("#downloads-list .task-row")
        expect(tasks).to_have_count(80)
        group = page.locator("#downloads-list .group-check")
        group.check(force=True)
        bar = page.locator("#downloads-selection")
        expect(bar).to_contain_text("81 selected")
        expect(group).to_be_checked()
        tasks.first.locator("input").uncheck(force=True)
        expect(group).to_have_js_property("indeterminate", True)
        group.check(force=True)
        group.uncheck(force=True)
        expect(bar).to_be_hidden()
        tasks.first.locator(".task-main").press("ControlOrMeta+a")
        expect(bar).to_contain_text("81 selected")
        page.locator("#downloads-list .show-more").click()
        expect(tasks).to_have_count(81)
        expect(tasks.last.locator("input")).to_be_checked()
        bar.get_by_role("button", name="Retry (81)").click()
        page.wait_for_function("calls.some(c => c.args.path === '/api/desktop/batch-action')")
        refs = self.call_body("/api/desktop/batch-action", page)["tasks"]
        self.assertCountEqual(refs, [{"batch_id": "live", "task_id": f"fail{i}"} for i in range(81)])

    def test_regression_settings_reject_unverified_replacement(self):
        page = self.page
        page.get_by_role("button", name="Settings", exact=True).click()
        page.get_by_role("button", name="Import YouTube cookies").click()
        row = page.locator('.cookie-row[data-platform="youtube"]')
        expect(row).to_have_attribute("data-installed", "true")
        for status, reason in (("expired", "expired"), ("unknown", "verify sign-in")):
            page.evaluate("status => window.rejectImport = status", status)
            row.get_by_role("button", name="Replace YouTube cookies").click()
            expect(row.locator(".callout")).to_contain_text(reason)
            self.assertTrue(self.call_body("/api/desktop/cookies")["validate"])
            expect(row).to_have_attribute("data-installed", "true")

    def test_regression_cookie_dialog_keeps_platform_focus_and_announces_result(self):
        page = self.page
        page.set_viewport_size({"width": 680, "height": 550})
        page.evaluate("""window.cookieChecks = [
            {platform:'youtube',status:'expired'}, {platform:'instagram',status:'unknown'},
            {platform:'bilibili',status:'missing'}]""")
        page.locator("#composer-links").fill("https://youtu.be/abcdefghijk\nhttps://instagram.com/p/demo/\nhttps://b23.tv/demo")
        page.locator("#composer-submit").click()
        dialog = page.locator("#cookie-check")
        recheck = dialog.get_by_role("button", name="Check Instagram again")
        recheck.press("Enter")
        expect(recheck).to_be_focused()
        expect(dialog.get_by_role("status")).to_contain_text("Instagram")
        page.evaluate("window.cookieChecks[1].status = 'expired'")
        recheck.press("Enter")
        replace = dialog.get_by_role("button", name="Replace Instagram cookies")
        expect(replace).to_be_focused()
        page.evaluate("window.nextCookie = null")
        replace.press("Enter")
        expect(replace).to_be_focused()
        page.evaluate("window.nextCookie = '/Users/GTD/cookies.txt'; window.rejectImport = 'invalid'")
        replace.press("Enter")
        expect(dialog.get_by_role("status")).to_contain_text("File not saved for Instagram")
        expect(replace).to_be_focused()
        page.evaluate("window.rejectImport = null")
        replace.press("Enter")
        expect(dialog.get_by_role("button", name="Import Bilibili cookies")).to_be_focused()

    def test_cookie_check_before_preview_and_validated_replacement(self):
        page = self.page
        link = "https://youtube.com/playlist?list=demo"
        page.evaluate("window.cookieChecks = [{platform:'youtube',status:'expired'}]")
        field = page.locator("#composer-links")
        field.fill(link)
        field.press("Enter")
        dialog = page.locator("#cookie-check")
        expect(dialog).to_contain_text("expired")
        page.keyboard.press("Escape")
        expect(dialog).to_be_hidden()
        expect(field).to_have_value(link)
        self.assertFalse(page.evaluate("calls.some(c => c.args.path === '/api/preview')"))
        page.locator("#composer-submit").click()
        page.evaluate("window.rejectImport = 'signed_out'")
        replace = dialog.get_by_role("button", name="Replace YouTube cookies")
        replace.click()
        expect(dialog).to_contain_text("File not saved")
        self.assertTrue(self.call_body("/api/desktop/cookies")["validate"])
        page.evaluate("window.rejectImport = null")
        replace.click()
        expect(page.locator("#collection")).to_be_visible()
        self.assertEqual(self.call_body("/api/preview"), {"inputs": [link]})

    def test_guest_continue_prompts_once_and_rechecks_next_link(self):
        page = self.page
        page.evaluate("window.cookieChecks = [{platform:'youtube',status:'missing'}]")
        field = page.locator("#composer-links")
        field.fill("https://youtu.be/abcdefghijk")
        field.press("Enter")
        page.get_by_role("button", name="Continue anyway").click()
        expect(page.locator("#downloads-list").get_by_text("Sample video")).to_be_visible()
        field.fill("https://youtube.com/playlist?list=demo")
        field.press("Enter")
        expect(page.locator("#collection")).to_be_visible()
        self.assertEqual(page.evaluate("calls.filter(c=>c.args.path==='/api/desktop/cookie-check').length"), 2)

    def test_retry_waits_for_cookie_recheck(self):
        page = self.open(RICH_BRIDGE)
        page.evaluate("window.cookieChecks = [{platform:'youtube',status:'unknown'}]")
        page.get_by_role("checkbox", name="Select Locked clip").check(force=True)
        page.get_by_role("button", name="Retry (1)").click()
        dialog = page.locator("#cookie-check")
        expect(dialog).to_contain_text("may still work")
        self.assertFalse(page.evaluate("calls.some(c=>c.args.path==='/api/desktop/batch-action')"))
        self.assertEqual(self.call_body("/api/desktop/cookie-check", page), {"platforms": ["youtube"]})
        page.evaluate("window.cookieChecks[0].status = 'valid'")
        dialog.get_by_role("button", name="Check YouTube again").click()
        expect(page.get_by_text("Retrying 1 task.")).to_be_visible()

    def test_collection_submission_and_bulk_cancellation(self):
        page = self.page
        page.get_by_role("textbox", name="Links or share text").fill("https://youtube.com/playlist?list=demo")
        page.locator("#composer-tracks").click()
        page.get_by_role("menuitemcheckbox", name="Download subtitles").click()
        page.get_by_role("menuitemcheckbox", name=re.compile("^Automatic captions")).click()
        page.keyboard.press("Escape")
        expect(page.locator("#composer-tracks")).to_have_attribute("aria-label", "Text tracks: Subtitles + auto")
        page.get_by_role("button", name="Download", exact=True).click()
        dialog = page.get_by_role("dialog", name="Select collection items")
        expect(dialog.get_by_text('<img src="evil"> First item', exact=True)).to_be_visible()
        expect(dialog.get_by_role("checkbox", name="Private item")).to_be_disabled()
        expect(dialog.get_by_text("Video · Automatic captions · /media/GTD")).to_be_visible()
        dialog.get_by_role("checkbox", name="Second item").uncheck()
        dialog.get_by_role("button", name="Add 1 item").click()
        expect(page.locator("#downloads-list").get_by_text("Sample video")).to_be_visible()
        expect(page.get_by_text("Added 1 task.")).to_be_visible()
        body = self.call_body("/api/download")
        self.assertEqual(body["selected_entry_ids"], ["one"])
        self.assertEqual(body["subtitle_options"], {"subtitles": True, "automatic": True, "danmaku": False})
        expect(page.get_by_text("9 MiB/s · 00:14 left")).to_be_visible()
        page.get_by_role("button", name=re.compile("^Sample video")).click()
        page.get_by_role("button", name="Open in browser").click()
        self.assertEqual(page.evaluate("window.calls.findLast(call => call.command === 'open_link').args"),
                         {"url": "https://example.test/testing"})
        page.get_by_role("checkbox", name="Select Sample video").check()
        page.get_by_role("toolbar", name="Selection actions").get_by_role("button", name="Cancel (1)").click()
        expect(page.get_by_role("list", name=re.compile("^Finished")).get_by_text("Cancelled", exact=True)).to_be_visible()
        expect(page.get_by_text("Cancelled 1 task.")).to_be_visible()
        self.assertEqual(self.call_body("/api/desktop/batch-action"), {
            "action": "cancel", "tasks": [{"batch_id": "downloads", "task_id": "task1"}],
        })
        page.get_by_role("button", name="Batches", exact=True).click()
        page.locator("#batch-tasks").get_by_role("checkbox", name="Select Sample video").check()
        page.get_by_role("button", name="Retry (1)").click()
        expect(page.locator("#batch-tasks .task-row")).to_have_attribute("data-tone", "active")
        self.assertEqual(self.call_body("/api/desktop/batch-action")["action"], "retry")

    def test_local_video_editor_at_minimum_window(self):
        page = self.page
        page.set_viewport_size({"width": 680, "height": 550})
        page.fill("#composer-links", "pending draft")
        page.click("#composer-from-file")
        page.click("#composer-tools")
        expect(page.locator("#media-video")).to_be_focused()
        page.fill("#media-start", "0:08.25")
        page.fill("#media-end", "4")
        expect(page.locator("#media-export")).to_be_disabled()
        page.fill("#media-end", "00:40")
        page.select_option("#media-crop", "1:1")
        page.select_option("#media-quality", "small")
        page.select_option("#media-limit", "720")
        page.select_option("#media-sound", "mute")
        page.locator("#media-frame").press("ArrowRight")
        expect(page.locator("#media-x")).to_have_value("422")
        page.fill("#media-y", "1")
        expect(page.locator("#media-export")).to_be_disabled()
        page.fill("#media-y", "0")
        page.click("#media-choose")
        expect(page.locator("#media-summary")).to_contain_text("720 × 720")
        # 720p square at 30 fps and .045 bits per pixel, 31.75 s, muted.
        mib = 720 * 720 * 30 * .045 * (40 - 8.25) / 8 / 1024**2
        expect(page.locator("#media-estimate")).to_contain_text(f"Estimated {mib:.1f} MiB")
        page.click("#media-export")
        expect(page.locator("#media-editor")).to_have_count(0)
        expect(page.locator("#composer-links")).to_have_value("pending draft")
        self.assertEqual(self.call_body("/api/desktop/extract"), {
            "path": "/Users/GTD/input 片.mp4", "audio_format": "source", "download_dir": "/media/新的目录",
            "media_type": "video", "stamp": "fixture", "options": {"quality": "small", "height": 720,
            "crop": "1080:1080:422:0", "tracks": "mute", "start": 8.25, "end": 40}})

    def test_media_editor_library_tracks_and_cancel(self):
        page = self.open(CATALOG_BRIDGE, {"width":390, "height":844})
        page.click("[data-view=library]")
        row = page.locator("#media-list article").nth(1)
        def open_editor():
            row.locator("[aria-haspopup=menu]").click()
            page.get_by_role("menuitem", name="Media tools").click()
            expect(page.locator("#media-frame")).to_be_visible()
        open_editor()
        page.keyboard.press("Escape")
        expect(page.locator("#media-editor")).to_have_count(0)
        expect(row.locator("[aria-haspopup=menu]")).to_be_focused()
        self.assertFalse(page.evaluate("window.calls.some(c => c.args.path === '/api/desktop/extract')"))
        open_editor()
        page.click("#media-audio")
        page.click("#media-all")
        page.click("#media-all")
        expect(page.locator("#media-export")).to_be_disabled()
        page.locator("#media-track-list label").nth(1).click()
        page.locator("#media-track-list label").nth(2).click()
        page.select_option("#media-format", "mp3")
        page.click("#media-export")
        expect(page.locator("#view-downloads")).to_be_visible()
        request = self.call_body("/api/desktop/extract", page)
        self.assertTrue(request["path"].endswith("Walking the harbour.mp4"))
        self.assertEqual(request["audio_format"], "mp3")
        self.assertEqual(request["options"], {"tracks": [2, 3]})

    def test_media_editor_seeks_only_latest_frame(self):
        page = self.page
        page.click("#composer-from-file")
        page.click("#composer-tools")
        expect(page.locator("#media-frame")).to_be_visible()
        page.evaluate("""() => {
          const invoke = window.__TAURI__.core.invoke;
          window.positions = [];
          window.__TAURI__.core.invoke = (command, args) => {
            if (args.path !== '/api/desktop/media') return invoke(command, args);
            positions.push(args.body.at);
            document.querySelector('#media-seek').dataset.request = args.body.at;
            if (positions.length === 1) return new Promise(resolve => {
              window.finishSeek = () => resolve({frame: null});
            });
            return window.mediaSample();
          };
        }""")
        seek = page.locator("#media-seek")
        seek.fill("1")
        expect(seek).to_have_attribute("data-request", "1")
        seek.fill("3")
        seek.fill("4.5")
        page.click("#media-mark-start")
        expect(page.locator("#media-start")).to_have_value("00:04.5")
        page.evaluate("window.finishSeek()")
        expect(seek).to_have_attribute("data-request", "4.5")
        self.assertEqual(page.evaluate("positions"), [1, 4.5])
        expect(page.locator("#media-frame")).to_be_visible()

    def test_media_editor_silent_video_and_changed_input(self):
        page = self.page
        page.evaluate("""() => {
          const sample = window.mediaSample;
          window.mediaSample = () => ({...sample(), tracks: []});
          const original = window.__TAURI__.core.invoke;
          window.__TAURI__.core.invoke = (command, args) => args.path === '/api/desktop/extract'
            ? Promise.reject(JSON.stringify({error_code:'INPUT_CHANGED'})) : original(command,args);
        }""")
        page.click("#composer-from-file")
        page.click("#composer-tools")
        expect(page.locator("#media-audio")).to_be_disabled()
        page.click("#media-export")
        expect(page.locator("#media-error")).to_contain_text("source file changed")
        page.keyboard.press("Escape")
        expect(page.locator("#composer-tools")).to_be_focused()

    def test_native_paths_settings_extraction_and_result_details(self):
        page = self.page
        page.get_by_role("button", name="Settings", exact=True).click()
        page.get_by_role("button", name="Choose folder").click()
        expect(page.get_by_label("Default output folder")).to_have_value("/media/新的目录")
        expect(page.get_by_text("Default folder updated.")).to_be_visible()
        self.assertEqual(self.call_body("/api/desktop/settings"), {"download_dir": "/media/新的目录"})
        expect(page.get_by_role("button", name="Use default")).to_be_visible()
        expect(page.get_by_text("Version 9.8.7")).to_be_visible()
        expect(page.get_by_text("/data/GTD", exact=True)).to_be_visible()
        expect(page.locator("#status-version")).to_have_text("v9.8.7")
        page.locator(".sidebar [data-scope=all]").click()
        expect(page.locator("#composer-folder")).to_have_attribute("aria-label", "Output folder: /media/新的目录")
        page.get_by_role("button", name="Settings", exact=True).click()
        page.get_by_role("button", name="Import YouTube cookies").click()
        expect(page.get_by_role("button", name="Remove YouTube cookies")).to_be_visible()
        page.get_by_role("radio", name="Light").check(force=True)
        expect(page.locator("html")).to_have_attribute("data-theme", "light")
        page.get_by_role("radio", name="简体中文").check(force=True)
        expect(page.get_by_role("heading", name="设置", exact=True)).to_be_visible()
        page.get_by_role("radio", name="English").check(force=True)
        expect(page.get_by_role("heading", name="Settings", exact=True)).to_be_visible()
        page.keyboard.press("ControlOrMeta+n")
        page.get_by_role("button", name="From file").click()
        expect(page.get_by_text("input 片.mp4", exact=True)).to_be_visible()
        expect(page.get_by_role("button", name="Extract audio", exact=True)).to_be_focused()
        page.locator("#composer-format").click()
        page.get_by_role("menuitemradio", name=re.compile("^MP3 V0")).click()
        expect(page.locator("#composer-hint")).to_contain_text("Converts the audio track to MP3 V0.")
        page.get_by_role("button", name="Extract audio", exact=True).click()
        page.get_by_role("button", name=re.compile("^Local sample")).click()
        expect(page.get_by_text("/media/GTD/extracted.mp3", exact=True)).to_be_visible()
        page.get_by_role("button", name="Show in folder", exact=True).click()
        self.assertEqual(self.call_body("/api/desktop/extract"), {
            "path": "/Users/GTD/input 片.mp4", "audio_format": "mp3", "download_dir": "/media/新的目录",
        })
        self.assertTrue(page.evaluate("window.calls.some(call => call.command === 'reveal_path')"))
        page.get_by_role("button", name="Extract again").click()
        expect(page.get_by_text("Running 1 task again.", exact=True)).to_be_visible()
        self.assertEqual(self.call_body("/api/desktop/batch-action")["action"], "redownload")

    def test_cookie_removal_confirms_and_errors_stay_in_their_row(self):
        page = self.page
        page.get_by_role("button", name="Settings", exact=True).click()
        page.get_by_role("button", name="Import YouTube cookies").click()
        expect(page.get_by_text("YouTube cookies imported.")).to_be_visible()
        page.get_by_role("button", name="Remove YouTube cookies").click()
        self.assertEqual(self.call_body("/api/desktop/cookies")["path"], "/Users/GTD/cookies.txt")
        page.get_by_role("button", name="Confirm removing YouTube cookies").click()
        expect(page.get_by_role("button", name="Import YouTube cookies")).to_be_visible()
        self.assertEqual(self.call_body("/api/desktop/cookies"), {"platform": "youtube", "path": None})
        page.evaluate("window.nextCookie = '/Users/GTD/broken.txt'")
        page.get_by_role("button", name="Import Instagram cookies").click()
        row = page.locator('.cookie-row[data-platform="instagram"]')
        expect(row.get_by_text("This is not a valid Netscape cookies.txt file.")).to_be_visible()
        expect(page.locator("#settings-notice")).to_be_hidden()

    def test_downloads_group_every_batch_by_state_and_link_errors_to_fixes(self):
        page = self.open(RICH_BRIDGE)
        titles = page.locator("#downloads-list .task-title")
        expect(titles).to_have_text(["Running clip", "Waiting clip", "Locked clip", "Rate limited song", "Finished clip", "Kyoto walk"])
        expect(page.locator("#downloads-list .group-label").nth(3)).to_have_text("Finished today")
        expect(page.locator("#downloads-list .group-label").first).to_have_text("In progress")
        expect(page.locator("#downloads-summary")).to_have_text("1 downloading · 1 queued · 5.0 MB/s")
        expect(page.locator(".sidebar [data-scope=attention]")).to_have_attribute("aria-label", "Needs attention, 2")
        page.locator("#downloads-list .task-main").first.focus()
        page.keyboard.press("ArrowDown")
        expect(page.locator("#downloads-list .task-main").nth(1)).to_be_focused()
        page.get_by_role("button", name=re.compile("^Finished clip")).click()
        expect(page.get_by_text("Unknown", exact=True)).to_be_visible()
        expect(page.get_by_text("30 fps", exact=True)).to_be_visible()
        page.get_by_role("button", name=re.compile("^Locked clip")).click()
        expect(page.get_by_text("AUTH_REQUIRED", exact=True)).to_be_visible()
        page.get_by_role("button", name="Update YouTube cookies").click()
        expect(page.get_by_role("heading", name="Settings", exact=True)).to_be_visible()
        expect(page.locator('.cookie-row[data-platform="youtube"] button').first).to_be_focused()
        page.locator(".sidebar [data-scope=completed]").click()
        expect(titles).to_have_text(["Finished clip", "Kyoto walk"])
        page.locator(".sidebar [data-scope=attention]").click()
        expect(titles).to_have_text(["Locked clip", "Rate limited song"])
        page.locator("#downloads-list .task-row").first.hover()
        page.get_by_role("button", name="More actions for Locked clip").click()
        page.get_by_role("menuitem", name="Dismiss").click()
        expect(titles).to_have_text(["Rate limited song"])
        expect(page.locator("#count-attention")).to_have_text("1")
        page.get_by_role("button", name="Undo").click()
        expect(page.locator("#count-attention")).to_have_text("2")
        page.locator("#downloads-search").fill("kyoto")
        expect(page.get_by_text("No tasks match “kyoto”.")).to_be_visible()
        page.get_by_role("button", name="1 more match in All downloads").click()
        expect(titles).to_have_text(["Kyoto walk"])

    def test_row_menus_follow_the_pointer_and_the_keyboard(self):
        page = self.open(RICH_BRIDGE)
        row = page.locator("#downloads-list .task-row", has_text="Finished clip")
        row.locator(".task-line").click(button="right")
        menu = page.get_by_role("menu")
        expect(menu.get_by_role("menuitem")).to_have_text([
            "Show in folder", "Copy path", "Open in browser", "Copy link", "Redownload", "Go to batch", "Show details",
        ])
        menu.get_by_role("menuitem", name="Show in folder").click()
        self.assertEqual(page.evaluate("window.calls.findLast(call => call.command === 'reveal_path').args"),
                         {"path": "/media/GTD/Finished clip.mp4"})
        main = row.locator(".task-main")
        main.focus()
        page.keyboard.press("Shift+F10")
        expect(page.get_by_role("menu")).to_be_visible()
        page.keyboard.press("Escape")
        expect(page.get_by_role("menu")).to_have_count(0)
        expect(main).to_be_focused()
        page.keyboard.press("Space")
        expect(page.get_by_role("toolbar", name="Selection actions")).to_contain_text("1 selected")
        page.keyboard.press("Escape")
        expect(page.get_by_role("toolbar", name="Selection actions")).to_be_hidden()
        row.hover()
        row.locator(".task-more").click()
        page.get_by_role("menuitem", name="Go to batch").click()
        expect(page.get_by_role("heading", name="Running clip and 3 more")).to_be_visible()

    def test_batches_list_searches_titles_and_retries_failures(self):
        page = self.open(RICH_BRIDGE)
        page.get_by_role("button", name="Batches", exact=True).click()
        expect(page.locator(".batch-name")).to_have_text(["Running clip and 3 more", "Kyoto walk and 1 more"])
        page.get_by_role("searchbox", name="Search batches").fill("rate limited")
        expect(page.locator(".batch-name")).to_have_text(["Kyoto walk and 1 more"])
        page.locator(".batch-item").first.click()
        expect(page.get_by_role("heading", name="Kyoto walk and 1 more")).to_be_visible()
        expect(page.get_by_text("Audio · Source FLAC")).to_be_visible()
        page.get_by_role("button", name="Retry failed (1)").click()
        self.assertEqual(self.call_body("/api/desktop/batch-action", page), {
            "action": "retry", "tasks": [{"batch_id": "old", "task_id": "busy"}],
        })
        expect(page.get_by_text("Retrying 1 task.")).to_be_visible()
        page.get_by_role("searchbox", name="Search batches").fill("nothing like this")
        expect(page.get_by_text("No batches match “nothing like this”.")).to_be_visible()

    def test_recent_folders_from_history_are_shared_and_do_not_change_the_default(self):
        paths = ["/media/GTD/", "/media/素材", "/media/素材/", "D:\\Clips", "d:/clips/",
                 "/other/素材", "/older/Archive"]
        bridge = BRIDGE.replace("return {batches: [", """return {batches: [
          ...%s.map((download_dir, i) => ({
            id: 'history' + i, download_dir, all_done: true, created_at: 1700000000 - i, total: 1,
          })),""" % json.dumps(paths)).replace("switch (args.path) {", """
          if (args.path.startsWith('/api/batch/history')) return {all_done: true, tasks: []};
          switch (args.path) {""")
        page = self.open(bridge, {"width": 680, "height": 550})
        folder = page.locator("#composer-folder")
        folder.click()
        menu = page.get_by_role("menu", name="Output folder")
        expect(menu.get_by_text("Recent folders")).to_be_visible()
        expect(menu.locator(".menu-hint")).to_have_text([paths[1], paths[3], paths[5]])
        menu.get_by_title(paths[5], exact=True).click()
        expect(folder).to_have_attribute("aria-label", "Output folder: /other/素材")
        page.get_by_role("radio", name="Audio").check(force=True)
        links = page.get_by_role("textbox", name="Links or share text")
        links.fill("https://youtu.be/solo")
        links.press("Enter")
        expect(page.get_by_text("Added 1 task.")).to_be_visible()
        self.assertEqual(self.call_body("/api/download", page)["download_dir"], paths[5])
        self.assertIsNone(self.call_body("/api/desktop/settings", page))
        folder.click()
        menu.get_by_role("menuitem", name=re.compile("^Use default folder")).click()
        expect(folder).to_have_attribute("aria-label", "Output folder: /media/GTD")
        page.reload()
        folder.click()
        expect(menu.get_by_title(paths[1], exact=True)).to_be_visible()

    def test_composer_adds_single_links_directly_and_takes_paste_and_drops(self):
        page = self.page
        page.context.grant_permissions(["clipboard-read", "clipboard-write"], origin="https://gtd.test")
        links = page.get_by_role("textbox", name="Links or share text")
        links.fill("https://youtu.be/solo")
        links.press("Enter")
        expect(page.get_by_text("Added 1 task.")).to_be_visible()
        self.assertEqual(self.call_body("/api/download")["selected_entry_ids"], ["solo"])
        expect(links).to_have_value("")
        page.evaluate("navigator.clipboard.writeText('https://youtu.be/one\\nhttps://youtu.be/two')")
        page.locator("#downloads-title").focus()
        page.keyboard.press("ControlOrMeta+v")
        expect(links).to_have_value("https://youtu.be/one\nhttps://youtu.be/two")
        expect(page.locator("#composer-count")).to_have_text("2 links")
        links.fill("")
        page.evaluate("""() => {
          const data = new DataTransfer();
          data.setData('text/uri-list', '# from a browser\\nhttps://youtu.be/dropped');
          const target = document.querySelector('#downloads-list');
          for (const type of ['dragenter', 'dragover', 'drop']) {
            target.dispatchEvent(new DragEvent(type, {bubbles: true, cancelable: true, dataTransfer: data}));
          }
        }""")
        expect(links).to_have_value("https://youtu.be/dropped")
        expect(page.locator("#drop-overlay")).to_be_hidden()
        links.fill("\n".join(f"https://youtu.be/{index}" for index in range(21)))
        expect(page.locator("#composer-count")).to_have_text("21 / 20 links")
        expect(page.get_by_text("Add up to 20 links at a time.")).to_be_visible()
        expect(page.get_by_role("button", name="Download", exact=True)).to_be_disabled()
        page.get_by_role("radio", name="Audio").check(force=True)
        page.locator("#composer-format").click()
        page.get_by_role("menuitemradio", name=re.compile("^Source FLAC")).click()
        page.reload()
        expect(page.locator("#composer-format .property-value")).to_have_text("Source FLAC")

    def test_collection_caps_selection_supports_ranges_and_filter_escape(self):
        page = self.open(BRIDGE.replace("""return {preview_id: 'preview', requires_selection: true, entries: [""", """return {preview_id: 'preview', requires_selection: true, truncated: true, entries: [
          ...Array.from({length: 120}, (_, index) => ({id: `e${index + 1}`, title: `Track ${index + 1}`, platform: 'youtube', position: index + 1, selectable: index !== 4})),"""))
        page.get_by_role("textbox", name="Links or share text").fill("https://youtube.com/playlist?list=long")
        page.get_by_role("button", name="Download", exact=True).click()
        dialog = page.get_by_role("dialog", name="Select collection items")
        search = dialog.get_by_role("searchbox", name="Filter by title")
        expect(search).to_be_focused()
        search.press("Escape")
        expect(dialog).to_be_hidden()
        expect(page.get_by_role("textbox", name="Links or share text")).to_be_focused()
        page.get_by_role("button", name="Download", exact=True).click()
        expect(dialog.get_by_text("YouTube + Bilibili · 123 items · 2 unavailable")).to_be_visible()
        expect(dialog.get_by_text("The preview reached the 1,000-item display limit.")).to_be_visible()
        expect(dialog.get_by_role("button", name="Add 100 items")).to_be_enabled()
        select_all = dialog.get_by_role("checkbox", name="Select first 100")
        select_all.uncheck()
        expect(dialog.get_by_role("button", name="Add items")).to_be_disabled()
        dialog.get_by_role("checkbox", name="Track 3", exact=True).check()
        dialog.get_by_role("checkbox", name="Track 8", exact=True).click(modifiers=["Shift"])
        expect(dialog.get_by_role("button", name="Add 5 items")).to_be_visible()
        search.fill("Track 11")
        expect(dialog.locator(".collection-entry")).to_have_count(11)
        search.press("Escape")
        expect(search).to_have_value("")
        expect(dialog).to_be_visible()
        dialog.get_by_role("button", name="Add 5 items").click()
        self.assertEqual(self.call_body("/api/download", page)["selected_entry_ids"], ["e3", "e4", "e6", "e7", "e8"])

    def test_unavailable_service_offers_reconnect(self):
        page = self.open("""
          window.allowConnect = false;
          window.__TAURI__ = {core: {invoke: async (command, args) => {
            if (!window.allowConnect) throw 'Could not reach GTD: connection refused';
            if (command !== 'api') return null;
            if (args.path === '/api/desktop/settings') return {download_dir: '', default_download_dir: '/media/GTD', theme: 'dark', language: 'en', cookies: {}};
            if (args.path === '/api/capabilities') return {aria2c_available: false};
            if (args.path === '/api/batches') return {batches: []};
            throw new Error(args.path);
          }}};
        """)
        banner = page.get_by_role("alert")
        expect(banner.get_by_text("GTD can't reach its download service")).to_be_visible()
        expect(page.locator("#composer-hint")).to_have_text("Available once the service is running")
        expect(page.get_by_role("button", name="Download", exact=True)).to_be_disabled()
        page.evaluate("window.allowConnect = true")
        banner.get_by_role("button", name="Reconnect").click()
        expect(banner).to_be_hidden()
        expect(page.locator("#status-text")).to_have_text("Service ready")
        expect(page.get_by_text("Capture. Convert. Keep.")).to_be_visible()

    def test_new_download_keeps_english_label_and_ctrl_shortcut(self):
        page = self.open(BRIDGE + "Object.defineProperty(navigator, 'platform', {value: 'Win32'});",
                         viewport={"width": 901, "height": 760})
        label = page.locator("#new-download .nav-label")
        keys = page.locator("#new-download .button-keys")
        expect(label).to_have_text("New download")
        expect(keys).to_have_text("Ctrl+N")
        for field in (label, keys):
            expect(field).to_be_visible()
            self.assertTrue(field.evaluate("""el => el.scrollWidth <= el.clientWidth + 1 &&
                el.offsetHeight < 1.9 * parseFloat(getComputedStyle(el).fontSize)"""))

    def test_compact_window_does_not_overflow(self):
        page = self.open(RICH_BRIDGE)
        for width, height in ((680, 550), (610, 520)):
            page.set_viewport_size({"width": width, "height": height})
            for target in ("[data-scope=all]", "[data-scope=attention]", "[data-view=batches]", "[data-view=settings]"):
                page.locator(f".sidebar {target}").click()
                self.assertEqual(page.evaluate("document.documentElement.scrollWidth"), width, target)
            page.locator(".sidebar [data-scope=all]").click()
            page.locator("#composer-tracks").click()
            self.assertEqual(page.evaluate("document.documentElement.scrollWidth"), width, "tracks menu")
            box = page.get_by_role("menu").bounding_box()
            self.assertLessEqual(box["x"] + box["width"], width)
            page.keyboard.press("Escape")
        self.assertTrue(page.evaluate("window.calls.some(call => call.command === 'renderer_ready')"))


if __name__ == "__main__":
    unittest.main()
