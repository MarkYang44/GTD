"""Real Chromium regression checks with local assets and mocked media APIs.

Run separately: python -m unittest discover -s tests/browser -p 'test_*.py'
"""
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright, expect
from werkzeug.serving import make_server, WSGIRequestHandler

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
BATCH_ID = 'a' * 32


class QuietHandler(WSGIRequestHandler):
    def log_request(self, *args, **kwargs):
        pass


class BrowserReliabilityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        previous = os.environ.get('GTD_HISTORY_PATH')
        os.environ['GTD_HISTORY_PATH'] = str(Path(cls.temp.name) / 'tasks.sqlite3')
        try:
            import app
        finally:
            if previous is None:
                os.environ.pop('GTD_HISTORY_PATH', None)
            else:
                os.environ['GTD_HISTORY_PATH'] = previous
        cls.addClassCleanup(app.task_manager.shutdown)
        # WebKit can open speculative connections while loading the form. An
        # idle connection must not block asset requests or the live planner.
        cls.server = make_server('127.0.0.1', 0, app.app, threaded=True, request_handler=QuietHandler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        def stop_server():
            cls.server.shutdown()
            cls.thread.join(5)
            cls.server.server_close()
        cls.addClassCleanup(stop_server)
        cls.url = f'http://127.0.0.1:{cls.server.server_port}'
        cls.playwright = sync_playwright().start()
        cls.addClassCleanup(cls.playwright.stop)
        cls.browser = cls.playwright.chromium.launch()
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        self.context = self.browser.new_context(viewport={'width': 1280, 'height': 800})
        self.addCleanup(self.context.close)
        self.context.add_init_script("localStorage.setItem('gtd_language_v1','en')")
        self.page = self.context.new_page()
        self.errors = []
        self.page.on('pageerror', lambda error: self.errors.append(str(error)))
        self.posts = []
        self.batch_status = 200
        self.batch = dict(id=BATCH_ID, created_at=1700000000, media_type='video',
                          total=1, completed=1, failed=0, cancelled=0, all_done=True,
                          tasks=[dict(id='task1', url='https://youtu.be/example', status='completed',
                                      result={'title': 'Saved movie'}, can_redownload=True)])
        self.context.route('**/api/**', self.route_api)
        # Keep browser tests independent of external font/image services.
        self.context.route('https://**/*', lambda route: route.abort())

    def route_api(self, route):
        request = route.request
        path = urlparse(request.url).path
        if request.method == 'POST':
            self.posts.append(path)
        if path == '/api/capabilities':
            route.fulfill(json={'aria2c_available': False, 'folder_picker_available': False})
        elif path == '/api/batches':
            route.fulfill(json={'batches': [{k: v for k, v in self.batch.items() if k != 'tasks'}]})
        elif path == '/api/batch/' + BATCH_ID:
            route.fulfill(status=self.batch_status, json=self.batch if self.batch_status == 200 else {})
        elif path == '/api/preview':
            route.fulfill(json=dict(preview_id='preview', title='下载预览（2 项）', title_is_generated=True,
                                    requires_selection=True, entries=[
                                        dict(id='one', title='第 1 项', title_is_generated=True, position=1, selectable=True),
                                        dict(id='two', title='中文原始标题', title_is_generated=False, position=2, selectable=True)]))
        elif path == '/api/download':
            route.fulfill(json={'batch_id': BATCH_ID, 'task_count': 1, 'download_dir': 'downloads'})
        else:
            route.fulfill(status=404, json={})

    def tearDown(self):
        self.assertEqual(self.errors, [], 'browser JavaScript errors')

    def test_standalone_srt_and_one_off_range(self):
        page = self.page
        page.route("**/api/output-plan", lambda route: route.continue_())
        page.route("**/api/preview", lambda route: route.fulfill(json={
            "preview_id": "one", "requires_selection": False,
            "entries": [{"id": "entry", "position": 1, "selectable": True, "title": "Demo"}]}))
        page.goto(self.url)
        page.fill("#videoUrls", "https://youtube.test/demo")
        page.click("#videoOpenOutput")
        page.check("#videoSrt")
        expect(page.locator("#videoQuality")).to_be_hidden()
        options = page.locator("#videoSections")
        options.locator('[data-part="language"]').select_option("en")
        options.locator('[data-part="secondary"]').select_option("zh-hans")
        options.locator('[data-part="clip"]').check()
        options.locator('[data-part="start"]').fill("01:22")
        options.locator('[data-part="end"]').fill("00:30")
        expect(page.locator("#videoExample")).to_have_attribute("data-error", "true")
        expect(page.locator("#videoApply")).to_be_disabled()
        options.locator('[data-part="end"]').fill("01:39.5")
        expect(page.locator("#videoExample")).to_contain_text(".srt")
        page.click("#videoApply")
        expect(page.locator("#videoDownloadButton")).to_have_accessible_name("Download subtitles")
        with page.expect_request("**/api/download") as request:
            page.click("#videoDownloadButton")
        data = request.value.post_data_json
        self.assertEqual(data["media_type"], "subtitle")
        self.assertEqual(data["output_options"], dict(language="en", secondary="zh-hans", start="01:22", end="01:39.5"))
        self.assertNotIn("subtitle_options", data)
        expect(page.locator("#videoOutputBadge")).not_to_contain_text("01:22")
        expect(page.locator("#videoOutputBadge")).to_contain_text("en + zh-hans")

    def test_recoverable_history_is_opened_without_starting_a_download(self):
        self.batch.update(completed=0, total=2, recoverable=2, paused=1, failed=1)
        task = dict(id="a1", status="paused", can_resume=True, can_cancel=True, can_move=True, queue_order=2,
                    title="Afternoon", url="https://youtube.test/demo")
        self.batch["tasks"] = [task, dict(task, id="a2", title="Morning", status="failed", can_retry=True,
                                          error={"error_code":"INTERRUPTED"}, queue_order=1)]
        page = self.page
        page.goto(self.url)
        rows = page.locator(".task-list li")
        expect(rows.first).to_contain_text("Morning")
        expect(rows.first.get_by_text("Retry", exact=True)).to_have_count(0)
        self.assertEqual(self.posts, [])
        with page.expect_request("**/task/a2/move") as request:
            rows.first.get_by_text("Move down", exact=True).click()
        self.assertEqual(request.value.post_data_json, {"target": "a1", "after": True})
        with page.expect_request("**/task/a2/resume"):
            rows.first.get_by_text("Resume", exact=True).click()

    def test_output_settings_real_planner_storage_and_download_payload(self):
        page = self.page
        page.route("**/api/output-plan", lambda route: route.continue_())
        page.route("**/api/capabilities", lambda route: route.fulfill(json={"aria2c_available": True}))
        page.set_viewport_size({"width": 390, "height": 844})
        page.goto(self.url)
        page.fill("#videoUrls", "https://youtube.test/demo")
        page.fill("#videoDownloadDir", "/Movies/旅行 Clips")
        page.locator("#videoTurboToggle").locator("..").click()
        page.locator("#videoSubtitlesToggle").locator("..").click()
        page.click("#videoOpenOutput")
        page.select_option("#videoQuality", "720p")
        page.select_option("#videoCodec", "h264")
        page.fill("#videoTemplate", "../{title}")
        expect(page.locator("#videoTemplate")).to_have_attribute("aria-invalid", "true")
        expect(page.locator("#videoApply")).to_be_disabled()
        page.fill("#videoTemplate", "{index} ")
        page.click('#videoOutput [data-token="title"]')
        expect(page.locator("#videoExample")).to_contain_text("001 Ocean Light.mkv")
        long_name = "文档资料" * 10
        page.fill("#videoPresetName", long_name)
        page.click("#videoPresetSave")
        expect(page.locator("#videoPreset")).to_have_value(long_name)
        self.assertGreaterEqual(page.locator("#videoPreset").bounding_box()["height"], 44)
        self.assertTrue(page.locator("#videoOutputFields").evaluate(
            "el => el.scrollWidth <= el.clientWidth + 2"))
        self.assertNotIn("youtube.test", page.evaluate("localStorage.getItem('gtd.output.v1.video')"))
        page.reload()
        page.fill("#videoUrls", "https://youtube.test/demo")
        page.click("#videoOpenOutput")
        page.select_option("#videoPreset", long_name)
        expect(page.locator("#videoQuality")).to_have_value("720p")
        page.keyboard.press("Escape")
        expect(page.locator("#videoDownloadDir")).to_have_value("")
        expect(page.locator("#videoSubtitlesToggle")).not_to_be_checked()
        page.click("#videoOpenOutput")
        page.select_option("#videoPreset", long_name)
        with page.expect_request("**/api/preview") as request:
            page.click("#videoInspect")
        expected = {"quality": "720p", "codec": "h264", "template": "{index} {title}"}
        self.assertEqual(request.value.post_data_json["output_options"], expected)
        expect(page.locator("#videoOpenOutput")).to_be_disabled()
        with page.expect_request("**/api/download") as request:
            page.click("#collectionSubmitButton")
        data = request.value.post_data_json
        self.assertEqual(data["output_options"], expected)
        self.assertEqual(data["download_dir"], "/Movies/旅行 Clips")
        self.assertEqual(data["speed_mode"], "turbo")
        self.assertTrue(data["subtitle_options"]["subtitles"])

    def test_output_single_preview_is_read_only_and_audio_stays_separate(self):
        page = self.page
        page.route("**/api/output-plan", lambda route: route.continue_())
        page.route("**/api/preview", lambda route: route.fulfill(json={
            "preview_id": "first", "is_single": True, "requires_selection": False, "entries": [{
                "id": "one", "title": "Sample", "position": 1, "selectable": True, "codec_fallback": True,
                "variant": {"resolution": "1280×720", "codec": "vp9", "bytes": 1048576, "fps": 24},
                "filename": "<b>sample</b>.mp4",
            }]}))
        page.goto(self.url)
        page.fill("#videoUrls", "https://youtube.test/first")
        page.click("#videoOpenOutput")
        page.select_option("#videoQuality", "1080p")
        page.click("#videoInspect")
        expect(page.locator("#collectionPreviewList")).to_contain_text("1280×720 · 24 fps · VP9")
        expect(page.locator("#collectionPreviewList")).to_contain_text("<b>sample</b>.mp4")
        self.assertNotIn("/api/download", self.posts)
        page.click('[onclick="cancelCollectionPreview()"]')
        page.fill("#audioUrls", "https://youtube.test/audio")
        page.click("#audioOpenOutput")
        page.fill("#audioTemplate", "{title}")
        expect(page.locator("#audioExample")).to_contain_text("Ocean Light.mp3")
        page.click("#audioApply")
        with page.expect_request("**/api/download") as request:
            page.click("#audioDownloadButton")
        data = request.value.post_data_json
        self.assertEqual(data["output_options"], {"template": "{title}"})
        self.assertNotIn("subtitle_options", data)

    def test_duplicate_partial_failure_and_saved_override(self):
        from test_desktop_workspace import MIXED_PREVIEW
        self.page.route("**/api/preview", lambda route: route.fulfill(json=MIXED_PREVIEW))
        self.page.goto(self.url)
        field = self.page.locator("#videoUrls")
        field.fill("one\n two \n\nthree\nfour\nfive\nsix")
        self.page.locator("#videoDownloadButton").click()
        entries = self.page.locator(".collection-entry-checkbox")
        expect(entries).to_have_count(6)
        self.assertEqual(entries.evaluate_all("items => items.map(i => i.checked)"),
                         [True, False, False, False, False, True])
        expect(entries.nth(1)).to_be_disabled()
        expect(entries.nth(4)).to_be_disabled()
        expect(self.page.locator("#collectionPreviewList")).to_contain_text("timed out")
        entries.nth(3).locator("..").click()
        with self.page.expect_request("**/api/download") as request:
            self.page.locator("#collectionSubmitButton").click()
        self.assertEqual(request.value.post_data_json["selected_entry_ids"], ["new", "saved", "missing"])
        expect(field).to_have_value("two")

    def test_video_subtitle_options_snapshot_and_audio_exclusion(self):
        self.page.goto(self.url)
        subtitles = self.page.locator('#videoSubtitlesToggle')
        automatic = self.page.locator('#videoAutomaticCaptionsToggle')
        danmaku = self.page.locator('#videoDanmakuToggle')
        expect(subtitles).not_to_be_checked()
        expect(danmaku).not_to_be_checked()
        expect(automatic).to_be_disabled()
        subtitles.locator("..").click()
        automatic.locator("..").click()
        subtitles.locator("..").click()
        expect(automatic).not_to_be_checked()
        expect(automatic).to_be_disabled()
        danmaku.locator("..").click()
        self.page.locator('#videoUrls').fill('https://youtu.be/example')
        self.page.locator('#videoDownloadButton').click()
        expect(danmaku).to_be_disabled()
        # Even a programmatic change after preview must not alter the snapshot.
        danmaku.evaluate('(el) => { el.checked = false; }')
        with self.page.expect_request('**/api/download') as request:
            self.page.locator('#collectionSubmitButton').click()
        self.assertEqual(request.value.post_data_json['subtitle_options'],
                         {'subtitles': False, 'automatic': False, 'danmaku': True})
        self.page.reload()
        subtitles.locator("..").click()
        automatic.locator("..").click()
        self.page.locator('#audioUrls').fill('https://youtu.be/example')
        self.page.locator('#audioDownloadButton').click()
        with self.page.expect_request('**/api/download') as request:
            self.page.locator('#collectionSubmitButton').click()
        self.assertNotIn('subtitle_options', request.value.post_data_json)

    def test_subtitle_result_language_and_mobile(self):
        self.batch['tasks'][0]['result'].update(subtitle_status='partial', subtitle_tracks=1,
            subtitle_warnings=['manual:en:unavailable'])
        self.page.goto(self.url)
        self.page.locator('#batchHistory').select_option(BATCH_ID)
        expect(self.page.locator('#task-container')).to_contain_text('Some subtitle tracks embedded')
        expect(self.page.locator('#task-container')).to_contain_text('Subtitles (en) unavailable')
        self.page.locator('label[for="guide-language-toggle"]').click()
        expect(self.page.locator('#task-container')).to_contain_text('仅嵌入部分字幕轨道')
        self.page.locator('label[for="theme-toggle"]').click()
        self.page.set_viewport_size({'width':375,'height':812})
        self.assertTrue(self.page.evaluate('document.documentElement.scrollWidth <= innerWidth'))
        self.page.locator('#videoSubtitleControl').screenshot(path='/tmp/gtd-subtitles-controls.png', animations='disabled')

    def test_default_video_omits_subtitle_options(self):
        self.page.goto(self.url)
        self.page.locator('#videoUrls').fill('https://youtu.be/example')
        self.page.locator('#videoDownloadButton').click()
        with self.page.expect_request('**/api/download') as request:
            self.page.locator('#collectionSubmitButton').click()
        self.assertNotIn('subtitle_options', request.value.post_data_json)

    def test_generated_preview_language_and_selection_survive_switch(self):
        self.page.goto(self.url)
        self.page.locator('#videoUrls').fill('https://youtu.be/example')
        self.page.locator('#videoDownloadButton').click()
        expect(self.page.locator('#collectionPreviewTitle')).to_have_text('Download preview (2 items) · Select items')
        titles = self.page.locator('.collection-entry-title')
        expect(titles).to_have_text(['Item 1', '中文原始标题'])
        first = self.page.locator('.collection-entry-checkbox').first
        first.uncheck()
        self.page.locator('label[for="guide-language-toggle"]').click()
        expect(titles).to_have_text(['第 1 项', '中文原始标题'])
        expect(first).not_to_be_checked()
        self.page.locator('label[for="guide-language-toggle"]').click()
        expect(titles).to_have_text(['Item 1', '中文原始标题'])
        expect(first).not_to_be_checked()
        self.page.locator('#collectionSubmitButton').click()
        expect(self.page.locator('#task-container')).to_contain_text('Saved movie')
        self.assertEqual(self.page.evaluate("localStorage.getItem('gtd_current_batch_v1')"), BATCH_ID)
        self.page.reload()
        expect(self.page.locator('#task-container .empty-state')).to_be_visible()
        self.page.locator('#batchHistory').select_option(BATCH_ID)
        expect(self.page.locator('#task-container')).to_contain_text('Saved movie')
        self.assertEqual(self.posts.count('/api/download'), 1, 'reload must not submit downloads')

    def test_history_selection_and_mobile_layout(self):
        self.page.set_viewport_size({'width': 375, 'height': 667})
        self.page.goto(self.url)
        expect(self.page.locator('#batchHistory option')).to_have_count(2)
        self.page.locator('#batchHistory').select_option(BATCH_ID)
        expect(self.page.locator('#task-container')).to_contain_text('Saved movie')
        expect(self.page.locator('#videoDownloadButton')).to_be_enabled()
        self.assertEqual(self.posts, [], 'viewing history must not submit downloads')
        box = self.page.locator('#batchHistory').bounding_box()
        self.assertGreaterEqual(box['x'], 0)
        self.assertLessEqual(box['x'] + box['width'], 375)

    def test_missing_saved_batch_releases_controls_and_clears_reference(self):
        self.batch_status = 404
        self.context.add_init_script(f"localStorage.setItem('gtd_current_batch_v1','{BATCH_ID}')")
        self.page.goto(self.url)
        expect(self.page.locator('#task-container .empty-state')).to_be_visible()
        expect(self.page.locator('#task-container a[href="/kozekilmu/tracks"]')).to_be_visible()
        self.page.locator('#batchHistory').select_option(BATCH_ID)
        expect(self.page.locator('#taskNotice')).to_contain_text('missing or expired')
        expect(self.page.locator('#task-container .empty-state')).to_be_visible()
        expect(self.page.locator('#videoDownloadButton')).to_be_enabled()
        self.assertIsNone(self.page.evaluate("localStorage.getItem('gtd_current_batch_v1')"))
        self.assertEqual(self.posts, [])

    def test_second_batch_runs_beside_the_first(self):
        first, second = 'b' * 32, 'c' * 32
        running = dict(total=1, active=1, queued=0, completed=0, failed=0, cancelled=0, all_done=False)
        batches = {
            first: dict(running, id=first, media_type='video', audio_format='mp3', total=2, queued=1, tasks=[
                dict(id='v1', url='https://youtu.be/one', title='Morning ferry', status='running',
                     progress={'percent_text': '35%'}, can_cancel=True),
                dict(id='v2', url='https://youtu.be/two', title='Harbour lights', status='queued', can_cancel=True)]),
            second: dict(running, id=second, media_type='audio', audio_format='mp3', tasks=[
                dict(id='a1', url='https://youtu.be/three', title='Evening tide', status='running', can_cancel=True)]),
        }
        accepted = iter([first, second])

        def route(route):
            path = urlparse(route.request.url).path
            if path == '/api/download':
                self.posts.append(path)
                route.fulfill(json={'batch_id': next(accepted), 'task_count': 1, 'download_dir': 'downloads'})
            elif path.rsplit('/', 1)[-1] in batches:
                route.fulfill(json=batches[path.rsplit('/', 1)[-1]])
            else:
                self.route_api(route)

        self.context.route('**/api/**', route)
        self.page.goto(self.url)
        self.page.locator('#videoUrls').fill('https://youtu.be/one\nhttps://youtu.be/two')
        self.page.locator('#videoDownloadButton').click()
        self.page.locator('#collectionSubmitButton').click()
        expect(self.page.locator('#task-container')).to_contain_text('Morning ferry')
        # The first batch keeps downloading while both cards and history stay usable.
        for selector in ('#videoUrls', '#audioUrls'):
            expect(self.page.locator(selector)).to_be_editable()
        expect(self.page.locator('#batchHistory')).to_be_enabled()
        self.page.locator('#audioUrls').fill('https://youtu.be/three')
        self.page.locator('#audioUrls').press('Control+Enter')
        self.page.locator('#collectionSubmitButton').click()
        groups = self.page.locator('#task-container .task-group')
        expect(groups).to_have_count(2)
        expect(groups.nth(0)).to_contain_text('Evening tide')
        expect(groups.nth(1)).to_contain_text('Morning ferry')
        expect(self.page.locator('#task-title')).to_have_text('Download tasks')
        expect(self.page.locator('#metric-active')).to_have_text('02')
        expect(self.page.locator('#metric-queue')).to_have_text('01')
        self.assertEqual(self.posts.count('/api/download'), 2)
        self.page.set_viewport_size({'width': 375, 'height': 812})
        self.assertTrue(self.page.evaluate('document.documentElement.scrollWidth <= innerWidth'))

    def test_refined_theme_on_all_pages_in_both_languages_and_mobile(self):
        for width in (1280, 375, 320):
            self.page.set_viewport_size({'width': width, 'height': 800})
            for route in ('/', '/guide', '/kozekilmu/tracks', '/kozekilmu'):
                with self.subTest(width=width, route=route):
                    self.page.goto(self.url + route)
                    styles = self.page.locator('body').evaluate("el => {const s=getComputedStyle(el); return {font:s.fontFamily, accent:s.getPropertyValue('--accent').trim(), primary:s.getPropertyValue('--primary').trim()}}")
                    self.assertTrue(styles['font'].startswith('-apple-system'), styles)
                    heading_font = self.page.locator('h1').first.evaluate("el=>getComputedStyle(el).fontFamily")
                    if route == '/guide':
                        self.assertIn('Cormorant Garamond', heading_font)
                        self.assertEqual(self.page.locator('h1').first.evaluate("el=>getComputedStyle(el).fontStyle"), 'italic')
                        self.assertIn('Palatino UI Italic', self.page.locator('.guide-intro').evaluate("el=>getComputedStyle(el).fontFamily"))
                    elif route == '/':
                        self.assertEqual(heading_font, styles['font'])
                        self.assertEqual(self.page.locator('h1').first.evaluate("el=>getComputedStyle(el).fontStyle"), 'normal')
                        self.assertEqual(self.page.locator('h1').first.evaluate("el=>getComputedStyle(el).fontWeight"), '700')
                    else:
                        self.assertIn('Palatino UI Italic', heading_font)
                    if route == '/kozekilmu/tracks':
                        self.assertIn('Palatino UI Italic', self.page.locator('.circuit-content h2').first.evaluate("el=>getComputedStyle(el).fontFamily"))
                    if route == '/':
                        for selector in ('.hero-kicker', '.hero-description'):
                            self.assertEqual(styles['font'], self.page.locator(selector).first.evaluate("el=>getComputedStyle(el).fontFamily"))
                        for selector in ('.metric-value', '.footer'):
                            self.assertIn('Palatino UI Italic', self.page.locator(selector).first.evaluate("el=>getComputedStyle(el).fontFamily"))
                        self.assertTrue(self.page.locator('#videoUrls').evaluate("el=>getComputedStyle(el).fontFamily").startswith('-apple-system'))
                    self.assertEqual(styles['accent'], '#00a19b')
                    self.assertEqual(styles['primary'], '#009b95')
                    self.assertEqual(self.page.locator('html').get_attribute('data-motion-profile'), 'calm')
                    for language in ('zh', 'en'):
                        if self.page.locator('html').get_attribute('data-guide-language') != language:
                            self.page.locator('label[for="guide-language-toggle"]').click()
                        expect(self.page.locator('html')).to_have_attribute('data-guide-language', language)
                        self.assertLessEqual(self.page.evaluate('document.documentElement.scrollWidth'), width)
                        box = self.page.locator('.topbar-actions').bounding_box()
                        self.assertLessEqual(box['x'] + box['width'], width)

    def test_download_workspace_is_immediate_and_stable_on_hover(self):
        self.page.goto(self.url)
        card = self.page.locator('#video-download-card')
        self.assertLess(self.page.locator('#videoUrls').bounding_box()['y'], 800)
        self.assertEqual(card.evaluate("el=>getComputedStyle(el).filter"), 'none')
        card.scroll_into_view_if_needed()
        before = card.bounding_box()
        before['y'] += self.page.evaluate('window.scrollY')
        card.hover()
        self.page.wait_for_timeout(350)
        after = card.bounding_box()
        after['y'] += self.page.evaluate('window.scrollY')
        self.assertAlmostEqual(before['y'], after['y'], delta=0.5)
        self.assertEqual(card.evaluate("el=>getComputedStyle(el).transform"), 'none')
        self.assertFalse(card.evaluate("el=>!!el.closest('[data-motion-reveal]')"))
        expect(self.page.locator('#videoUrls')).to_be_editable()

    def test_reduced_motion_remains_readable(self):
        self.page.emulate_media(reduced_motion='reduce')
        self.page.goto(self.url + '/kozekilmu/tracks')
        self.assertEqual(self.page.locator('h1').evaluate("el=>getComputedStyle(el).opacity"), '1')
        self.assertEqual(self.page.locator('h1').evaluate("el=>getComputedStyle(el).filter"), 'none')
        self.assertEqual(self.page.locator('h1').evaluate("el=>getComputedStyle(el).transform"), 'none')

    def test_recommendation_height_animation_reverses_and_releases_layout(self):
        self.page.goto(self.url + '/kozekilmu/tracks')
        details = self.page.locator('.circuit-card details[data-recommendations]').first
        summary = details.locator(':scope > summary')
        summary.scroll_into_view_if_needed()
        body = details.locator('.recommendation-content')
        # Pause the first animation as it is created, before any driver round trip.
        # Otherwise a busy CI worker can finish all 260 ms before we inspect it.
        body.evaluate("""el => {
            const animate = el.animate;
            el.animate = function (...args) {
                delete this.animate;
                const animation = animate.apply(this, args);
                animation.pause();
                animation.currentTime = 130;
                return animation;
            };
        }""")
        summary.press('Enter')
        self.assertTrue(details.evaluate("el=>el.getAnimations({subtree:true}).some(a=>a.effect.getKeyframes().some(k=>'height' in k))"))
        middle = body.bounding_box()['height']
        self.assertGreater(middle, 0)
        self.assertLess(middle, body.evaluate('el=>el.scrollHeight'))
        summary.press('Enter')
        expect(details).not_to_have_attribute('open', '')
        summary.press('Space')
        expect(summary).to_have_attribute('aria-expanded', 'true')
        expect(body).to_have_js_property('inert', False)
        self.page.wait_for_function("!document.querySelector('.recommendation-content').getAnimations().length")
        self.assertAlmostEqual(body.bounding_box()['height'], body.evaluate('el=>el.scrollHeight'), delta=1)
        self.page.locator('label[for="guide-language-toggle"]').click()
        self.assertAlmostEqual(body.bounding_box()['height'], body.evaluate('el=>el.scrollHeight'), delta=1)

    def test_recommendations_respect_reduced_motion_and_native_fallback(self):
        self.page.emulate_media(reduced_motion='reduce')
        self.page.goto(self.url + '/kozekilmu/tracks')
        details = self.page.locator('.circuit-card details[data-recommendations]').first
        details.locator(':scope > summary').click()
        expect(details).to_have_attribute('open', '')
        self.assertEqual(details.evaluate('el=>el.getAnimations({subtree:true}).length'), 0)
        details.locator(':scope > summary').click()
        expect(details).not_to_have_attribute('open', '')
        self.context.route('**/static/js/recommendations.js', lambda route: route.abort())
        self.page.reload()
        details.locator(':scope > summary').click()
        expect(details).to_have_attribute('open', '')
        expect(details.locator('.recommendation-group').first).to_be_visible()

    def test_lmu_navigation_matches_between_pages(self):
        for width in (1440, 1280, 580, 375):
            self.page.set_viewport_size({'width': width, 'height': 800})
            for language in ('zh', 'en'):
                snapshots = []
                for route in ('/kozekilmu/tracks', '/kozekilmu'):
                    self.page.goto(self.url + route)
                    if self.page.locator('html').get_attribute('data-guide-language') != language:
                        self.page.locator('label[for="guide-language-toggle"]').click()
                    snapshots.append(self.page.locator('.easter-nav-link').evaluate_all("""links=>links.map(el=>{
                        const s=getComputedStyle(el), box=el.getBoundingClientRect();
                        const label=[...el.children].find(c=>getComputedStyle(c).display!=='none');
                        const t=getComputedStyle(label);
                        return {text:el.innerText.trim(), x:box.x, y:box.y, width:box.width, height:box.height,
                            font:s.font, spacing:s.letterSpacing, padding:s.padding,
                            labelFont:t.font, labelSpacing:t.letterSpacing, labelMargin:t.marginLeft};
                    })"""))
                self.assertEqual(snapshots[0], snapshots[1], (width, language))

    def test_theme_switch_defaults_dark_and_persists_across_pages(self):
        self.page.goto(self.url)
        expect(self.page.locator('html')).to_have_attribute('data-theme', 'dark')
        toggle = self.page.locator('#theme-toggle')
        expect(toggle).not_to_be_checked()
        self.page.locator('label[for="theme-toggle"]').click()
        expect(toggle).to_be_checked()
        self.assertEqual(self.page.evaluate("localStorage.getItem('gtd_theme_v1')"), 'light')
        self.page.locator('#videoUrls').fill('https://youtu.be/example')
        self.page.locator('label[for="guide-language-toggle"]').click()
        expect(toggle).to_be_checked()
        expect(self.page.locator('#videoUrls')).to_have_value('https://youtu.be/example')
        other = self.context.new_page()
        other.goto(self.url + '/guide')
        expect(other.locator('html')).to_have_attribute('data-theme', 'light')
        other.locator('label[for="theme-toggle"]').click()
        expect(self.page.locator('html')).to_have_attribute('data-theme', 'dark')
        other.close()
        self.page.reload()
        expect(toggle).not_to_be_checked()

    def test_light_palette_and_navigation_on_all_routes(self):
        self.context.add_init_script("localStorage.setItem('gtd_theme_v1','light')")
        for width in (1280, 375, 320):
            self.page.set_viewport_size({'width': width, 'height': 800})
            navs = []
            for route in ('/', '/guide', '/kozekilmu/tracks', '/kozekilmu'):
                self.page.goto(self.url + route)
                expect(self.page.locator('html')).to_have_attribute('data-theme', 'light')
                expect(self.page.locator('#theme-toggle')).to_be_checked()
                style = self.page.locator('body').evaluate("el=>{const s=getComputedStyle(el);return {bg:s.backgroundColor,color:s.color,primary:s.getPropertyValue('--primary').trim(),scheme:s.colorScheme}}")
                self.assertEqual(style['bg'], 'rgb(245, 245, 247)')
                self.assertEqual(style['color'], 'rgb(29, 29, 31)')
                self.assertEqual(style['primary'], '#00765d')
                self.assertEqual(style['scheme'], 'light')
                self.assertLessEqual(self.page.evaluate('document.documentElement.scrollWidth'), width)
                for selector in ('.topbar-actions', '.theme-toggle', '.language-toggle'):
                    box = self.page.locator(selector).bounding_box()
                    self.assertGreaterEqual(box['x'], 0)
                    self.assertLessEqual(box['x'] + box['width'], width)
                if route.startswith('/kozekilmu'):
                    navs.append(self.page.locator('.easter-nav').bounding_box())
                if route == '/':
                    self.page.locator('#videoUrls').focus()
                    self.assertEqual(self.page.locator('#videoUrls').evaluate('el=>getComputedStyle(el).backgroundColor'), 'rgb(250, 252, 251)')
                if route == '/kozekilmu/tracks':
                    self.page.locator('details[data-recommendations] > summary').first.click()
                    expect(self.page.locator('.recommendation').first).to_be_visible()
                    self.assertEqual(self.page.locator('.recommendation').first.evaluate('el=>getComputedStyle(el).backgroundColor'), 'rgb(250, 252, 251)')
            self.assertEqual(navs[0], navs[1])

    def test_mobile_guide_anchor_clears_theme_header(self):
        for width in (375, 320):
            self.page.set_viewport_size({'width': width, 'height': 800})
            self.page.goto(self.url + '/guide')
            link = self.page.locator('.guide-toc-list a:visible').nth(2)
            target = link.get_attribute('href')
            link.click()
            self.page.wait_for_function("""target => {
                const heading = document.getElementById(decodeURIComponent(target.slice(1)));
                const y = heading.getBoundingClientRect().top;
                return y >= document.querySelector('.topbar').getBoundingClientRect().bottom && y < 200;
            }""", arg=target)
