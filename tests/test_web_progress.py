import json
import re
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import app as web_app
import downloader
from collection_resolver import CollectionEntry, CollectionPreview
from task_control import TaskManager

TEMPLATE_PATH = Path("templates/index.html")


def frontend_template_source():
    return TEMPLATE_PATH.read_text(encoding="utf-8")


def frontend_script_source():
    return Path("static/js/index.js").read_text(encoding="utf-8")


def frontend_style_source():
    return Path("static/css/index.css").read_text(encoding="utf-8")


def frontend_surface_source():
    return "\n".join(
        (
            frontend_template_source(),
            frontend_style_source(),
            frontend_script_source(),
        )
    )


def task_render_signature_source():
    source = frontend_script_source()
    return source.split("function taskRenderSignature(batch) {", 1)[1].split(
        "\n  }\n\n  document.addEventListener", 1
    )[0]


def css_rule(css, selector):
    """Return the declarations of the first rule written exactly for ``selector``."""
    match = re.search(r"(?:^|\n)\s*" + re.escape(selector) + r"\s*\{([^}]*)\}", css)
    return match.group(1) if match else None


class WebConfigurationTests(unittest.TestCase):
    def test_url_paste_limit_harness(self):
        result = subprocess.run(
            ["node", "tests/js/url_paste_limit_harness.js"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_task_render_harness(self):
        result = subprocess.run(
            ["node", "tests/js/task_render_harness.js"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_concurrent_batches_harness(self):
        result = subprocess.run(
            ["node", "tests/js/concurrent_batches_harness.js"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Concurrent batches harness passed", result.stdout)

    def test_homepage_serves_the_rendered_static_assets_with_expected_mime_types(self):
        client = web_app.app.test_client()
        homepage = client.get("/")
        html = homepage.get_data(as_text=True)

        self.assertEqual(homepage.status_code, 200)
        stylesheet_urls = re.findall(
            r'<link rel="stylesheet" href="([^"]+)">', html
        )
        script_urls = re.findall(
            r'<script defer src="([^"]+)"></script>', html
        )
        self.assertEqual(
            stylesheet_urls,
            ["/static/css/index.css", "/static/css/motion.css", "/static/css/language.css", "/static/css/theme.css"],
        )
        self.assertEqual(
            script_urls,
            ["/static/js/motion.js", "/static/js/task_api.js", "/shared/bytes.js", "/shared/sections.js",
             "/static/js/output.js", "/static/js/index.js"],
        )

        for stylesheet_url in stylesheet_urls:
            stylesheet = client.get(stylesheet_url)
            self.addCleanup(stylesheet.close)
            self.assertEqual(stylesheet.status_code, 200)
            self.assertEqual(stylesheet.mimetype, "text/css")
        for script_url in script_urls:
            script = client.get(script_url)
            self.addCleanup(script.close)
            self.assertEqual(script.status_code, 200)
            self.assertEqual(script.mimetype, "text/javascript")

    def test_download_pages_share_one_self_contained_stylesheet(self):
        client = web_app.app.test_client()
        refined = Path("static/css/refined.css").read_text(encoding="utf-8")
        for route in ("/", "/extract-audio"):
            with self.subTest(route=route):
                html = client.get(route).get_data(as_text=True)
                self.assertIn("/static/css/index.css", html)
                self.assertNotIn("/static/css/refined.css", html)
                self.assertNotIn("01 / ", html, "numbered eyebrow labels are gone")
                self.assertNotIn("02 / ", html)
        # The guide and LMU pages keep refined.css without download-only overrides.
        self.assertNotIn(".download-page", refined)
        self.assertIn("/static/css/refined.css", client.get("/guide").get_data(as_text=True))

    def test_feedback_is_inline_instead_of_blocking_dialogs(self):
        html = web_app.app.test_client().get("/").get_data(as_text=True)
        for notice_id in ("videoNotice", "audioNotice", "collectionNotice", "taskNotice"):
            self.assertIn(f'id="{notice_id}" role="alert" hidden', html)
        for count_id in ("videoUrlCount", "audioUrlCount"):
            self.assertIn(f'id="{count_id}" hidden', html)
        self.assertIn('aria-keyshortcuts="Control+Enter Meta+Enter"', html)
        self.assertNotIn("alert(", frontend_script_source())
        self.assertNotIn("alert(", Path("static/js/extract_audio.js").read_text(encoding="utf-8"))

    def test_local_extraction_is_offered_inside_the_audio_card(self):
        html = web_app.app.test_client().get("/").get_data(as_text=True)
        audio_card = html.split('id="audio-download-card"', 1)[1].split("</section>", 1)[0]
        self.assertIn('class="inline-link" href="/extract-audio"', audio_card)
        hero = html.split('class="hero"', 1)[1].split("</section>", 1)[0]
        self.assertNotIn("/extract-audio", hero)

    def test_frontend_exports_all_static_and_dynamic_inline_handlers(self):
        template = frontend_template_source()
        script = frontend_script_source()

        self.assertIn(
            "{{ url_for('static', filename='css/index.css') }}",
            template,
        )
        self.assertRegex(
            template,
            r'<script defer src="\{\{ url_for\(\'static\', filename=\'js/index\.js\'\) \}\}"></script>',
        )
        self.assertNotIn("<style", template)
        self.assertNotIn("<script>", template)

        exports_match = re.search(
            r"Object\.assign\(window, \{(?P<exports>.*?)\n  \}\);",
            script,
            re.DOTALL,
        )
        self.assertIsNotNone(exports_match)
        exported_handlers = set(
            re.findall(
                r"^    ([A-Za-z_$][A-Za-z0-9_$]*),$",
                exports_match.group("exports"),
                re.MULTILINE,
            )
        )
        handler_pattern = r'on[A-Za-z]+\s*=\s*["\']([A-Za-z_$][A-Za-z0-9_$]*)\('
        template_handlers = set(re.findall(handler_pattern, template))
        dynamic_handlers = set(re.findall(handler_pattern, script))

        self.assertIn("updateCollectionSelection", dynamic_handlers)
        self.assertIn("operateTask", dynamic_handlers)
        self.assertSetEqual(
            (template_handlers | dynamic_handlers) - exported_handlers,
            set(),
        )

    def test_web_exposes_multi_resolution_character_favicons(self):
        html = web_app.app.test_client().get("/").get_data(as_text=True)
        expected_pngs = {
            "favicon-16x16.png": (16, 16),
            "favicon-32x32.png": (32, 32),
            "favicon-48x48.png": (48, 48),
            "favicon-64x64.png": (64, 64),
            "character-icon-128x128.png": (128, 128),
            "character-icon-192x192.png": (192, 192),
            "apple-touch-icon.png": (180, 180),
            "android-chrome-192x192.png": (192, 192),
            "android-chrome-512x512.png": (512, 512),
        }

        for filename, expected_size in expected_pngs.items():
            path = Path("static/icons") / filename
            header = path.read_bytes()[:24]
            self.assertEqual(header[:8], b"\x89PNG\r\n\x1a\n")
            size = (
                int.from_bytes(header[16:20], "big"),
                int.from_bytes(header[20:24], "big"),
            )
            self.assertEqual(size, expected_size)

        ico_header = Path("static/icons/favicon.ico").read_bytes()[:6]
        self.assertEqual(ico_header, b"\x00\x00\x01\x00\x06\x00")
        manifest = json.loads(Path("static/site.webmanifest").read_text("utf-8"))
        self.assertEqual(manifest["name"], "GTD — Generalized Transmedia Downloader")
        self.assertEqual(manifest["short_name"], "GTD")
        self.assertEqual([icon["sizes"] for icon in manifest["icons"]], ["192x192", "512x512"])
        legacy_icon = web_app.app.test_client().get("/favicon.ico")
        self.assertEqual(legacy_icon.status_code, 200)
        self.assertIn(
            legacy_icon.mimetype,
            {"image/x-icon", "image/vnd.microsoft.icon"},
        )
        legacy_icon.close()
        self.assertIn('/static/icons/favicon.ico', html)
        self.assertIn('/static/icons/apple-touch-icon.png', html)
        self.assertIn('/static/site.webmanifest', html)

    def test_character_icon_replaces_ready_and_empty_state_arrow_responsively(self):
        html = web_app.app.test_client().get("/").get_data(as_text=True)
        html += frontend_style_source()
        self.assertIn('class="service-status" href="/kozekilmu/tracks" aria-label="打开隐藏的 LMU 赛道指南"', html)
        self.assertIn('class="service-avatar"', html)
        self.assertIn('character-icon-128x128.png?v=20260811', html)
        self.assertIn('character-icon-192x192.png?v=20260811', html)
        self.assertIn(' 1x, ', html)
        self.assertIn(' 2x, ', html)
        self.assertIn(' 3x"', html)
        self.assertIn('.service-avatar {', html)
        self.assertIn('.empty-state .icon img {', html)
        self.assertIn('.empty-state .icon { width: 60px;', html)
        self.assertNotIn('class="service-dot"', html)
        self.assertNotIn('<span>READY</span>', html)
        self.assertNotIn('<div class="icon">↘</div>', html)
        service_status_css = html.split('.service-status {', 1)[1].split('}', 1)[0]
        empty_icon_css = html.split('.empty-state .icon {', 1)[1].split('}', 1)[0]
        for css in (service_status_css, empty_icon_css):
            self.assertNotIn('border:', css)
            self.assertNotIn('background:', css)
            self.assertNotIn('box-shadow:', css)
        self.assertIn('@media (hover: hover) and (pointer: fine)', html)
        self.assertIn('.service-status:hover,', html)
        self.assertIn('.empty-state .icon:hover {', html)
        self.assertIn('inset 0 0 0 1px var(--border-strong)', html)

    def test_readme_uses_current_project_directory_name(self):
        readme = (Path("README.md").read_text(encoding="utf-8")
                  + Path("docs/REFERENCE.md").read_text(encoding="utf-8"))

        self.assertIn('<h1 align="center">GTD</h1>', readme)
        self.assertIn('<strong>Generalized Transmedia Downloader</strong>', readme)
        self.assertIn("GTD stands for Generalized Transmedia Downloader.", readme)
        self.assertIn("git clone https://github.com/MarkYang44/GTD.git", readme)
        self.assertIn("cd GTD", readme)
        self.assertNotIn("Ytb_Ins_Video_Download", readme)

    def test_web_startup_banner_uses_current_project_name(self):
        source = Path("app.py").read_text(encoding="utf-8")
        readme = (Path("README.md").read_text(encoding="utf-8")
                  + Path("docs/REFERENCE.md").read_text(encoding="utf-8"))

        expected = "🎬 GTD — Generalized Transmedia Downloader — Web 模式"
        self.assertIn(expected, source)
        self.assertIn(expected, readme)
        self.assertNotIn("Ytb/Ins/Bili Downloader", source)
        self.assertNotIn("Ytb/Ins/Bili Downloader", readme)

    def test_gtd_rename_preserves_compatibility_identifiers(self):
        frontend = Path("static/js/index.js").read_text(encoding="utf-8")
        logging_source = Path("download_logging.py").read_text(encoding="utf-8")
        acceleration = Path("bilibili_acceleration.py").read_text(encoding="utf-8")

        self.assertIn(
            '"multiple-video-downloader.download-directory-history.v1"',
            frontend,
        )
        self.assertIn('f"multiple_video_downloader.{resolved}"', logging_source)
        self.assertIn('os.environ.get("MVD_ARIA2C_PATH")', acceleration)

    def test_default_web_listener_supports_lan_access_on_8233(self):
        readme = (Path("README.md").read_text(encoding="utf-8")
                  + Path("docs/REFERENCE.md").read_text(encoding="utf-8"))
        source = Path("app.py").read_text(encoding="utf-8")

        self.assertEqual(web_app.WEB_HOST, "0.0.0.0")
        self.assertEqual(web_app.WEB_PORT, 8233)
        self.assertIn("http://127.0.0.1:8233", readme)
        self.assertIn("http://<本机局域网 IP>:8233", readme)
        self.assertIn("局域网访问", source)
        self.assertIn("不要将 8233 端口映射到公网", readme)
        self.assertNotIn("http://127.0.0.1:5000", readme)

    def test_web_uses_one_bounded_process_task_manager(self):
        self.assertEqual(
            web_app.task_manager._max_batches,
            web_app.MAX_STORED_BATCHES,
        )
        self.assertFalse(hasattr(web_app, "_batches"))

    def test_readme_documents_new_task_collection_and_audio_features(self):
        readme = (Path("README.md").read_text(encoding="utf-8")
                  + Path("docs/REFERENCE.md").read_text(encoding="utf-8"))

        for text in (
            "取消、重试与重新下载",
            "播放列表、合集与分 P",
            "原始音频",
            "WAV",
            "logs/downloader.jsonl",
            "浏览器扩展",
        ):
            self.assertIn(text, readme)


class WebProgressStateTests(unittest.TestCase):
    def test_frontend_polling_is_serial_and_visibility_aware(self):
        source = frontend_script_source()

        self.assertNotIn("setInterval(pollStatus", source)
        self.assertIn("pollInFlight", source)
        self.assertIn("document.hidden", source)
        self.assertIn('document.addEventListener("visibilitychange"', source)

    def test_frontend_immediately_polls_when_an_active_page_becomes_visible(self):
        source = frontend_script_source()
        visibility_handler = source.split(
            'document.addEventListener("visibilitychange", () => {', 1
        )[1].split("\n  });", 1)[0]

        self.assertIn("!document.hidden", visibility_handler)
        self.assertIn("pollingActive", visibility_handler)
        self.assertIn("!pollInFlight", visibility_handler)
        self.assertIn("pollStatus()", visibility_handler)

    def test_frontend_skips_unchanged_task_dom_render(self):
        source = frontend_script_source()

        # Each batch keeps its own signature, so one batch's update leaves the others alone.
        self.assertIn("if (!force && signature === group.renderSignature) return;", source)

    def test_frontend_task_render_signature_includes_dynamic_card_fields(self):
        signature = task_render_signature_source()

        for field in (
            "url: task.url",
            "postprocessing: task.postprocessing",
            "speed_mode_used: task.speed_mode_used",
            "turbo_fallback: task.turbo_fallback",
            "error: task.error",
            "can_cancel: task.can_cancel",
            "can_retry: task.can_retry",
            "can_redownload: task.can_redownload",
        ):
            self.assertIn(field, signature)

    def test_frontend_has_four_audio_formats_and_collection_preview(self):
        html = frontend_surface_source()

        for value in ("mp3", "flac", "source", "wav"):
            self.assertIn(f'value="{value}"', html)
        self.assertIn('id="collectionPreview"', html)
        self.assertIn("renderCollectionPreview", html)
        self.assertIn("selectedEntryIds", html)
        self.assertIn("最多选择 100 项", html)
        self.assertIn('id="collectionSelectAll"', html)
        self.assertIn("toggleCollectionSelectAll", html)
        self.assertIn("atLimit && !input.checked", html)

    def test_frontend_has_cancel_retry_redownload_and_retry_failed_actions(self):
        html = frontend_surface_source()

        self.assertIn("operateTask('cancel'", html)

    def test_collection_preview_uses_incremental_rendering(self):
        html = frontend_surface_source()

        self.assertIn('id="collectionLoadMoreButton"', html)
        self.assertIn("COLLECTION_PAGE_SIZE", html)
        self.assertIn("loadMoreCollectionEntries", html)
        self.assertIn("预览仅展示前 1000 项", html)
        self.assertIn("operateTask('retry'", html)
        self.assertIn("operateTask('redownload'", html)
        self.assertIn("retryFailedTasks", html)
        self.assertIn("极速任务不可取消", html)

    def test_frontend_renders_structured_error_and_attempt_history(self):
        html = frontend_surface_source()

        self.assertIn("error_code", html)
        self.assertIn("suggestion", html)
        self.assertIn("attempt_count", html)
        self.assertIn("attempts", html)
        self.assertIn("formatAttemptTime(attempt.started_at)", html)
        self.assertIn("formatAttemptTime(attempt.finished_at)", html)

    def test_frontend_renders_speed_and_eta_inside_task_card(self):
        html = frontend_surface_source()

        self.assertIn("renderDownloadProgress", html)
        self.assertIn("下载速度", html)
        self.assertIn("预计剩余", html)
        self.assertIn("progress.total_size_text", html)
        self.assertIn("预计总大小", html)

    def test_frontend_has_separate_video_and_audio_download_inputs(self):
        html = frontend_surface_source()

        self.assertIn('id="videoUrls"', html)
        self.assertIn('id="audioUrls"', html)
        self.assertIn('id="videoDownloadButton"', html)
        self.assertIn('id="audioDownloadButton"', html)
        self.assertIn("startDownload('video')", html)
        self.assertIn("startDownload('audio')", html)

    def test_frontend_has_mp3_and_source_flac_selector(self):
        html = frontend_surface_source()

        self.assertIn('id="audioFormatMp3"', html)
        self.assertIn('id="audioFormatFlac"', html)
        self.assertIn('name="audioFormat"', html)
        self.assertRegex(
            html,
            r'id="audioFormatMp3"[^>]*value="mp3"[^>]*checked',
        )
        self.assertIn("formatInputs", html)
        self.assertIn("formatInput.disabled = disabled", html)

    def test_paired_cards_align_rows_without_spacer_markup(self):
        html = frontend_surface_source()

        self.assertNotIn("format-control-spacer", html)
        self.assertIn("grid-template-rows: subgrid", frontend_style_source())
        # Both cards expose the same six row slots so their fields line up.
        template = frontend_template_source()
        for card_id in ("video-download-card", "audio-download-card"):
            card = template.split(f'id="{card_id}"', 1)[1].split("\n    </section>", 1)[0]
            for slot in ('class="card-header"', 'class="url-field"', 'class="card-options"',
                         'class="download-location-control"', 'class="turbo-control"', 'class="card-actions"'):
                self.assertEqual(card.count(slot), 1, (card_id, slot))

    def test_subtitle_options_are_checkboxes_not_a_segmented_choice(self):
        template = frontend_template_source()
        control = template.split('id="videoSubtitleControl"', 1)[1].split("</fieldset>", 1)[0]
        self.assertEqual(control.count('class="check-option"'), 3)
        self.assertNotIn('class="format-option"', control)
        self.assertIn(".check-option input:checked + span::before", frontend_style_source())

    def test_frontend_submits_and_renders_audio_format_details(self):
        html = frontend_surface_source()

        self.assertIn(
            "audio_format: settings.audioFormat",
            html,
        )
        self.assertIn('input[name="audioFormat"]:checked', html)
        self.assertIn("源站未提供 FLAC，已自动回退至 MP3 V0", html)
        self.assertIn("source_acodec", html)
        self.assertIn("source_abr_kbps", html)

    def test_frontend_sends_media_type_from_each_card(self):
        # Which controls lock, and for how long, is exercised by concurrent_batches_harness.js.
        html = frontend_surface_source()

        self.assertIn('media_type: settings.standalone ? "subtitle" : settings.mediaType', html)
        self.assertIn("videoDownloadButton", html)
        self.assertIn("audioDownloadButton", html)

    def test_frontend_has_independent_video_and_audio_turbo_switches(self):
        html = frontend_surface_source()

        self.assertIn('id="videoTurboToggle"', html)
        self.assertIn('id="audioTurboToggle"', html)
        self.assertEqual(
            html.count('class="turbo-title"'),
            2,
        )
        # Each switch is named by its visible title.
        self.assertIn('id="videoTurboToggle" aria-labelledby="videoTurboTitle"', html)
        self.assertIn('id="audioTurboToggle" aria-labelledby="audioTurboTitle"', html)
        self.assertIn('fetch("/api/capabilities")', html)
        self.assertIn("aria2c_available", html)

    def test_frontend_submits_section_speed_mode(self):
        html = frontend_surface_source()

        self.assertIn(
            'const turbo = control.turboToggle.checked && !standalone && !control.outputPanel?.output()?.end;',
            html,
        )
        self.assertIn(
            'speedMode: turbo ? "turbo" : "standard",',
            html,
        )
        self.assertIn(
            "speed_mode: settings.speedMode",
            html,
        )
        self.assertIn("body: JSON.stringify(payload)", html)

    def test_download_location_history_keeps_three_recent_browser_local_paths(self):
        html = frontend_surface_source()

        for media_type in ("video", "audio"):
            prefix = f'{media_type}DownloadDirHistory'
            self.assertIn(f'id="{prefix}Button"', html)
            self.assertIn(f'id="{prefix}" role="listbox"', html)
            self.assertIn(
                f"toggleDownloadDirectoryHistory('{media_type}', event)",
                html,
            )
        self.assertIn("const DOWNLOAD_DIRECTORY_HISTORY_LIMIT = 3;", html)
        self.assertIn("localStorage.getItem(DOWNLOAD_DIRECTORY_HISTORY_KEY)", html)
        self.assertIn("localStorage.setItem(", html)
        self.assertIn("sanitizeDownloadDirectoryHistory", html)
        self.assertIn("rememberDownloadDirectory(data.download_dir);", html)
        self.assertIn("暂无最近使用的位置", html)
        self.assertIn(".download-location-field { width: 100%; }", html)

    def test_frontend_renders_turbo_and_fallback_states(self):
        html = frontend_surface_source()

        self.assertIn("高速下载中", html)
        self.assertIn("极速模式不可用，已切换标准模式", html)
        self.assertIn('t.speed_mode_used === "turbo"', html)
        self.assertIn("!t.turbo_fallback", html)

    def test_frontend_renders_postprocessing_stage_and_explanation(self):
        html = frontend_surface_source()

        self.assertIn("t.postprocessing.stage_text", html)
        self.assertIn("t.postprocessing.detail_text", html)
        self.assertIn("正在处理媒体文件", html)

    def test_frontend_renders_audio_results_without_video_resolution(self):
        html = frontend_surface_source()

        self.assertIn('batch.media_type === "audio"', html)
        self.assertIn("格式:", html)
        self.assertIn("音频编码:", html)

    def test_task_metadata_wraps_long_output_paths_on_mobile(self):
        html = frontend_surface_source()

        self.assertRegex(
            html,
            r"\.task-meta\s*\{[^}]*overflow-wrap:\s*anywhere",
        )

    def test_homepage_has_no_hidden_decorative_layers(self):
        template = frontend_template_source()
        css = frontend_style_source()

        self.assertNotIn("hero-orbit", template + css)
        self.assertNotIn("body::before", css)
        self.assertNotIn("body::after", css)
        self.assertNotIn(".card::before", css)

    def test_frontend_uses_dark_petronas_theme_tokens(self):
        css = frontend_style_source().lower()

        self.assertIn("--background: #101817", css)
        self.assertIn("--surface: #16201f", css)
        self.assertIn("--primary: #009b95", css)
        self.assertIn("--accent: #00a19b", css)
        # Fields and warnings are tokens, so the light theme needs no per-component overrides.
        self.assertIn("--field: #0b1111", css)
        theme = Path("static/css/theme.css").read_text(encoding="utf-8").lower()
        self.assertIn("--field: #fafcfb", theme)
        self.assertIn("--warning: #865600", theme)

    def test_frontend_has_operational_metrics_with_expected_defaults(self):
        html = frontend_surface_source()
        template = frontend_template_source()

        self.assertRegex(html, r'id="metric-active"[^>]*>00<')
        self.assertRegex(html, r'id="metric-queue"[^>]*>00<')
        self.assertRegex(html, r'id="metric-limit"[^>]*>03<')
        # Live counts sit with the tasks they describe, labelled in both languages.
        self.assertLess(template.index('id="task-card"'), template.index('id="metric-active"'))
        self.assertIn('<span data-guide-copy="zh">下载中</span><span data-guide-copy="en">Active</span>', template)
        metric_value_rule = css_rule(frontend_style_source(), ".metric-value")
        self.assertIsNotNone(metric_value_rule)
        self.assertIn("font-variant-numeric: tabular-nums", metric_value_rule)
        self.assertIn("font-family: var(--editorial-font)", metric_value_rule)

    def test_homepage_keeps_interactive_workspace_out_of_entrance_and_tilt_motion(self):
        template = frontend_template_source()

        self.assertIn('id="hero-title" data-motion-reveal', template)
        self.assertIn('id="metric-active" data-motion-number', template)
        self.assertIn('id="metric-queue" data-motion-number', template)
        self.assertIn('id="metric-limit" data-motion-number', template)
        for surface_id in (
            "video-download-card",
            "audio-download-card",
            "collectionPreview",
            "task-card",
        ):
            self.assertNotRegex(template, rf'id="{surface_id}"[^>]*data-motion-(?:surface|reveal)')
        self.assertNotRegex(
            template,
            r'class="[^"]*task-item[^"]*"[^>]*data-motion-reveal',
        )

    def test_homepage_delegates_shared_motion_to_motion_system(self):
        source = frontend_script_source()

        self.assertNotIn("function initializeExperience", source)
        self.assertNotIn("new IntersectionObserver", source)
        self.assertNotIn('matchMedia("(pointer: fine)")', source)
        self.assertIn("window.MotionSystem?.setNumber(element, nextValue)", source)

    def test_metric_bridge_falls_back_and_deduplicates_inflight_targets(self):
        script = r'''
const assert = require("assert");
const fs = require("fs");

class ClassList {
  constructor() { this.addCounts = {}; }
  add(...names) { names.forEach((name) => { this.addCounts[name] = (this.addCounts[name] || 0) + 1; }); }
  remove() {}
}
class Element {
  constructor() {
    this.textContent = "00";
    this.classList = new ClassList();
    this.dataset = {};
    this.hidden = true;
    this.innerHTML = "";
    this.style = {};
    this.value = "";
  }
  addEventListener() {}
  appendChild() {}
  replaceChildren() {}
  setAttribute() {}
  focus() {}
  contains() { return false; }
  get offsetWidth() { return 0; }
}
const elements = new Map();
global.document = {
  hidden: false,
  getElementById(id) {
    if (!elements.has(id)) elements.set(id, new Element());
    return elements.get(id);
  },
  querySelectorAll() { return []; },
  querySelector() { return null; },
  addEventListener() {},
  createElement() { return new Element(); },
  createTextNode() { return {}; },
};
global.window = { MotionSystem: {}, setTimeout() {} };
global.fetch = () => Promise.reject(new Error("offline"));
const source = fs.readFileSync("static/js/index.js", "utf8");
new Function(`${source}\nwindow.__setOperationalMetrics = setOperationalMetrics;`)();

const active = elements.get("metric-active");
window.__setOperationalMetrics(0, 0);
assert.strictEqual(active.classList.addCounts["metric-flash"], undefined);
assert.doesNotThrow(() => window.__setOperationalMetrics(2, 0));
assert.strictEqual(active.textContent, "02");
assert.strictEqual(active.classList.addCounts["metric-flash"], 1);

const calls = [];
window.MotionSystem = { setNumber(element, value) { calls.push([element, value]); } };
window.__setOperationalMetrics(3, 4);
const callsAfterChange = calls.length;
const flashesAfterChange = active.classList.addCounts["metric-flash"];
window.__setOperationalMetrics(3, 4);
assert.strictEqual(calls.length, callsAfterChange);
assert.strictEqual(active.classList.addCounts["metric-flash"], flashesAfterChange);
window.__setOperationalMetrics(2, 4);
assert.deepStrictEqual(
  calls.filter(([element]) => element === active).map(([, value]) => value),
  ["03", "02"],
);
'''
        result = subprocess.run(
            ["node", "-e", script], capture_output=True, text=True, check=False
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_frontend_computes_active_and_queued_task_counts(self):
        html = frontend_surface_source()

        # Counts come from each batch and are summed across the panel.
        self.assertIn("function batchWorkCounts(batch)", html)
        self.assertIn("Number.isInteger(batch.active)", html)
        self.assertIn("Number.isInteger(batch.queued)", html)
        self.assertIn('task.status === "queued"', html)
        self.assertIn('padStart(2, "0")', html)

    def test_frontend_uses_shared_progressive_motion_and_reduced_motion_fallback(self):
        html = frontend_surface_source()

        self.assertIn('id="scroll-progress"', html)
        self.assertNotIn('id="pointer-light"', html)
        self.assertIn("data-motion-reveal", html)
        self.assertIn('href="{{ url_for(\'static\', filename=\'css/motion.css\') }}"', html)
        self.assertIn('src="{{ url_for(\'static\', filename=\'js/motion.js\') }}"', html)
        self.assertNotIn("data-reveal", html)
        self.assertNotIn("IntersectionObserver", frontend_script_source())
        self.assertNotIn("requestAnimationFrame", frontend_script_source())
        self.assertIn("prefers-reduced-motion: reduce", html)

    def test_frontend_has_approved_page_structure_without_service_label(self):
        html = frontend_surface_source()

        self.assertIn('class="topbar"', html)
        self.assertIn('class="hero', html)
        self.assertIn('class="download-grid"', html)
        self.assertIn('class="task-panel', html)
        self.assertIn("Capture. Convert. Keep.", html)
        self.assertNotIn("LOCAL SERVICE · 8233", html)

    def test_frontend_uses_mark_yang_brand_copy(self):
        html = frontend_surface_source()

        self.assertIn(
            "<title>GTD — Generalized Transmedia Downloader</title>",
            html,
        )
        self.assertIn(
            '<div class="brand">Designed by Mark Yang</div>',
            html,
        )
        self.assertNotIn("/ DOWNLOADER", html)
        self.assertIn(
            '<strong><span data-guide-copy="zh">最高画质视频，或最高音质音频下载。</span>',
            html,
        )
        self.assertIn('<h2 id="video-card-title"><span data-guide-copy="zh">最高画质视频</span>', html)
        self.assertIn("源站可获取的最高画质，默认输出 MP4。", html)
        self.assertIn("开启任一项将输出 MKV", html)
        self.assertNotIn("最高质量视频", html)
        self.assertIn("粘贴链接，其余交给下载队列。", html)
        self.assertIn(
            "请仅下载自己拥有权利、获得授权或平台允许下载的视频或音频。 -- Kozeki Ui",
            html,
        )
        self.assertIn(
            "Please only download videos or audio that you own, are authorized to use, or the platform permits you to download. -- Kozeki Ui",
            html,
        )
        self.assertIn('class="footer-line footer-line-en"', html)
        self.assertNotIn('<span class="brand-mark">YD</span>', html)
        self.assertNotIn('<span class="brand-mark">MARK YANG</span>', html)

    def test_frontend_loads_only_cormorant_google_font(self):
        html = frontend_surface_source()

        self.assertIn("fonts.googleapis.com/css2?", html)
        self.assertIn("family=Cormorant+Garamond:ital,wght@1,400", html)
        self.assertIn("display=swap", html)
        self.assertNotIn("family=Allura", html)
        self.assertNotIn("family=Manrope", html)

    def test_frontend_applies_display_editorial_and_ui_typography(self):
        css = frontend_style_source()

        # Keep the signature distinct and use system typography for the heading and controls.
        self.assertIn('@font-face {', css)
        self.assertIn('font-family: "Palatino UI Italic";', css)
        self.assertIn('local("Palatino Italic")', css)
        self.assertIn('local("Palatino-Italic")', css)
        self.assertIn('--font: -apple-system, BlinkMacSystemFont,', css)
        self.assertIn('--ui-font: var(--font);', css)
        self.assertIn('--editorial-font: "Palatino UI Italic", Palatino,', css)
        self.assertIn('--display-font: "Cormorant Garamond", Georgia, serif;', css)
        self.assertIn("font-family: var(--ui-font);", css_rule(css, "body"))

        brand_rule = css_rule(css, ".brand")
        for declaration in ("font-family: var(--display-font);", "font-style: italic;",
                            "font-weight: 400;", "font-size: var(--type-section);"):
            self.assertIn(declaration, brand_rule)
        self.assertIn(".brand { font-size: var(--type-subtitle); }", css)

        hero_title_rule = css_rule(css, ".hero h1")
        for declaration in ("font-family: var(--ui-font);", "font-weight: var(--weight-title);",
                            "font-size: var(--type-hero);"):
            self.assertIn(declaration, hero_title_rule)
        for selector in (".hero-kicker", ".hero-description"):
            self.assertIn("font-family: var(--ui-font);", css_rule(css, selector))
        for selector in (".metric-label", ".metric-value", ".footer"):
            self.assertIn("font-family: var(--editorial-font);", css_rule(css, selector))
        self.assertIn("font-size: var(--type-micro);", css_rule(css, ".hero-kicker"))

    def test_text_stays_legible_at_twelve_pixels_or_more(self):
        # Count each usage, including repeats, without counting unused desktop-only tokens.
        css = frontend_style_source()
        scale = dict(re.findall(r"--(type-[\w-]+):\s*([^;]+);", css))
        resolved = re.sub(r"var\(--(type-[\w-]+)\)", lambda match: scale[match[1]], css)
        sizes = [int(size) for size in re.findall(r"font-size:\s*(?:clamp\()?(\d+)px", resolved)]
        self.assertGreaterEqual(min(sizes), 11)
        self.assertLessEqual(sizes.count(11), 4)


class WebDownloadApiTests(unittest.TestCase):
    def setUp(self):
        self.client = web_app.app.test_client()

    def test_download_api_defaults_to_video_batch(self):
        with patch.object(web_app.task_manager, "create_batch") as create:
            create.return_value = {"id": "batch", "total": 1, "download_dir": "/tmp/downloads"}
            response = self.client.post(
                "/api/download",
                json={"urls": ["https://youtu.be/example"]},
            )

        self.assertEqual(response.status_code, 200)
        args = create.call_args.args
        self.assertEqual(args[1], downloader.VIDEO)
        self.assertEqual(args[2], downloader.MP3)

    def test_download_api_creates_audio_batch_and_forwards_media_type(self):
        with patch.object(web_app.task_manager, "create_batch") as create:
            create.return_value = {"id": "batch", "total": 1, "download_dir": "/tmp/downloads"}
            response = self.client.post(
                "/api/download",
                json={
                    "urls": ["https://youtu.be/example"],
                    "media_type": downloader.AUDIO,
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(create.call_args.args[1], downloader.AUDIO)
        self.assertEqual(create.call_args.args[2], downloader.MP3)

    def test_download_api_creates_flac_audio_batch(self):
        with patch.object(web_app.task_manager, "create_batch") as create:
            create.return_value = {"id": "batch", "total": 1, "download_dir": "/tmp/downloads"}
            response = self.client.post(
                "/api/download",
                json={
                    "urls": ["https://b23.tv/example"],
                    "media_type": downloader.AUDIO,
                    "audio_format": downloader.FLAC,
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(create.call_args.args[2], downloader.FLAC)

    def test_download_api_rejects_unknown_and_non_string_audio_format(self):
        for value in ("ogg", [downloader.FLAC]):
            with (
                self.subTest(value=value),
                patch.object(web_app.task_manager, "create_batch") as create,
            ):
                response = self.client.post(
                    "/api/download",
                    json={
                        "urls": ["https://youtu.be/example"],
                        "media_type": downloader.AUDIO,
                        "audio_format": value,
                    },
                )

                self.assertEqual(response.status_code, 400)
                self.assertIn("音频格式", response.get_json()["error"])
                create.assert_not_called()

    def test_download_api_rejects_unknown_media_type(self):
        with patch.object(web_app.task_manager, "create_batch") as create:
            response = self.client.post(
                "/api/download",
                json={
                    "urls": ["https://youtu.be/example"],
                    "media_type": "unknown",
                },
            )

        self.assertEqual(response.status_code, 400)
        self.assertIn("下载类型", response.get_json()["error"])
        create.assert_not_called()

    def test_download_api_rejects_non_string_media_type(self):
        with patch.object(web_app.task_manager, "create_batch") as create:
            response = self.client.post(
                "/api/download",
                json={
                    "urls": ["https://youtu.be/example"],
                    "media_type": [downloader.AUDIO],
                },
            )

        self.assertEqual(response.status_code, 400)
        self.assertIn("下载类型", response.get_json()["error"])
        create.assert_not_called()

    def test_download_api_rejects_non_object_json_without_starting_a_thread(self):
        for payload in ([], "https://youtu.be/example"):
            with (
                self.subTest(payload=payload),
                patch.object(web_app.task_manager, "create_batch") as create,
            ):
                response = self.client.post("/api/download", json=payload)

                self.assertEqual(response.status_code, 400)
                self.assertIn("JSON 对象", response.get_json()["error"])
                create.assert_not_called()

    def test_download_api_rejects_invalid_url_list_types_early(self):
        for urls in (
            "https://youtu.be/example",
            ["https://youtu.be/example", 42],
        ):
            with (
                self.subTest(urls=urls),
                patch.object(web_app.task_manager, "create_batch") as create,
            ):
                response = self.client.post(
                    "/api/download",
                    json={"urls": urls},
                )

                self.assertEqual(response.status_code, 400)
                self.assertIn("链接列表", response.get_json()["error"])
                create.assert_not_called()

    def test_download_api_keeps_valid_urls_and_reports_rejected_entries(self):
        with patch.object(web_app.task_manager, "create_batch") as create:
            create.return_value = {"id": "batch", "total": 1, "download_dir": "/tmp/downloads"}
            response = self.client.post(
                "/api/download",
                json={
                    "urls": [
                        "not-a-url",
                        "https://youtu.be/example",
                        "https://example.com/unsupported",
                    ]
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(create.call_args.args[0]), 1)
        payload = response.get_json()
        self.assertEqual(payload["rejected_count"], 2)
        self.assertEqual(len(payload["rejected"]), 2)


class ConcurrentBatchApiTests(unittest.TestCase):
    """The page submits new links while earlier batches run; the API must accept that."""

    def test_second_submission_runs_while_the_first_batch_is_still_downloading(self):
        first_started = threading.Event()
        release_first = threading.Event()

        def runner(url, **kwargs):
            if url.endswith("/first"):
                first_started.set()
                release_first.wait(5)
            return {"title": url.rsplit("/", 1)[-1], "filepath": f"/tmp/{url.rsplit('/', 1)[-1]}.mp4"}

        manager = TaskManager(runner)
        self.addCleanup(manager.shutdown)
        self.addCleanup(release_first.set)
        with tempfile.TemporaryDirectory() as temporary:
            client = web_app.create_app({
                "TESTING": True,
                "GTD_HISTORY_PATH": str(Path(temporary) / "tasks.sqlite3"),
                "GTD_UPLOAD_ROOT": str(Path(temporary) / "uploads"),
            }, manager=manager).test_client()
            first = client.post("/api/download", json={"urls": ["https://youtu.be/first"], "download_dir": temporary})
            self.assertEqual(first.status_code, 200)
            self.assertTrue(first_started.wait(2))

            second = client.post("/api/download", json={
                "urls": ["https://youtu.be/second"], "media_type": "audio", "download_dir": temporary})
            self.assertEqual(second.status_code, 200)
            second_id = second.get_json()["batch_id"]
            deadline = time.monotonic() + 5
            while not client.get(f"/api/batch/{second_id}").get_json()["all_done"]:
                self.assertLess(time.monotonic(), deadline, "the second batch must not wait for the first")
                time.sleep(0.01)

            running = client.get(f"/api/batch/{first.get_json()['batch_id']}").get_json()
            self.assertEqual((running["active"], running["all_done"]), (1, False))
            saved = {batch["id"]: batch for batch in client.get("/api/batches").get_json()["batches"]}
            self.assertEqual(saved[second_id]["completed"], 1)
            self.assertFalse(saved[first.get_json()["batch_id"]]["all_done"])
            release_first.set()
            self.assertTrue(manager.wait_for_idle())


class WebTurboApiTests(unittest.TestCase):
    def setUp(self):
        self.client = web_app.app.test_client()

    def test_capabilities_reports_aria2_boolean(self):
        with patch(
            "app.aria2c_path",
            return_value="/opt/homebrew/bin/aria2c",
        ):
            response = self.client.get("/api/capabilities")

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload["aria2c_available"], True)
        self.assertIn("default_download_dir", payload)
        self.assertIsInstance(payload["folder_picker_available"], bool)

    def test_download_defaults_to_standard_speed_mode(self):
        with patch.object(web_app.task_manager, "create_batch") as create:
            create.return_value = {"id": "batch", "total": 1, "download_dir": "/tmp/downloads"}
            response = self.client.post(
                "/api/download",
                json={"urls": ["https://b23.tv/example"]},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(create.call_args.args[3], downloader.STANDARD)

    def test_download_forwards_turbo_to_background_thread(self):
        with patch.object(web_app.task_manager, "create_batch") as create:
            create.return_value = {"id": "batch", "total": 1, "download_dir": "/tmp/downloads"}
            response = self.client.post(
                "/api/download",
                json={
                    "urls": ["https://b23.tv/example"],
                    "media_type": downloader.AUDIO,
                    "speed_mode": downloader.TURBO,
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(create.call_args.args[3], downloader.TURBO)

    def test_download_rejects_non_string_and_unknown_speed_modes(self):
        for value in (["turbo"], "warp"):
            with self.subTest(value=value), patch(
                "app.task_manager.create_batch"
            ) as create:
                response = self.client.post(
                    "/api/download",
                    json={
                        "urls": ["https://b23.tv/example"],
                        "speed_mode": value,
                    },
                )

                self.assertEqual(response.status_code, 400)
                self.assertIn("速度模式", response.get_json()["error"])
                create.assert_not_called()


class WebTaskOperationApiTests(unittest.TestCase):
    def setUp(self):
        self.client = web_app.app.test_client()

    def test_preview_returns_collection_entries(self):
        preview = {
            "preview_id": "preview-1",
            "title": "List",
            "platform": "youtube",
            "is_single": False,
            "requires_selection": True,
            "entries": [
                {"id": "1:a", "title": "A", "selectable": True}
            ],
        }
        with patch("app.resolve_inputs") as resolve:
            resolve.return_value.id = "preview-1"
            resolve.return_value.to_dict.return_value = preview
            response = self.client.post(
                "/api/preview",
                json={
                    "inputs": [
                        "https://youtube.com/playlist?list=x"
                    ]
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["preview_id"], "preview-1")

    def test_preview_submission_rejects_more_than_100(self):
        response = self.client.post(
            "/api/download",
            json={
                "preview_id": "preview-1",
                "selected_entry_ids": [str(index) for index in range(101)],
                "media_type": "video",
            },
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.get_json()["error_code"], "INVALID_REQUEST")

    def test_cancel_conflict_returns_409_structured_error(self):
        with patch.object(
            web_app.task_manager,
            "cancel",
            side_effect=ValueError("极速任务不可取消"),
        ):
            response = self.client.post("/api/batch/b/task/t/cancel")

        self.assertEqual(response.status_code, 409)
        self.assertIn("error_code", response.get_json())

    def test_audio_api_accepts_source_and_wav(self):
        for value in ("source", "wav"):
            with self.subTest(value=value), patch.object(
                web_app.task_manager,
                "create_batch",
            ) as create:
                create.return_value = {
                    "id": "b",
                    "total": 1,
                    "download_dir": "/tmp/downloads",
                }
                response = self.client.post(
                    "/api/download",
                    json={
                        "urls": ["https://youtu.be/example"],
                        "media_type": "audio",
                        "audio_format": value,
                    },
                )

                self.assertEqual(response.status_code, 200)

    def test_selected_preview_entries_keep_user_order_and_metadata(self):
        preview = CollectionPreview(
            "selection-preview",
            "Parts",
            "bilibili",
            (
                CollectionEntry(
                    "1:p1",
                    "P1",
                    "bilibili",
                    "https://www.bilibili.com/video/BV1?p=1",
                    1,
                    None,
                    True,
                    None,
                ),
                CollectionEntry(
                    "2:p2",
                    "P2",
                    "bilibili",
                    "https://www.bilibili.com/video/BV1?p=2",
                    2,
                    None,
                    True,
                    None,
                ),
            ),
            False,
            True,
        )
        web_app.preview_store.put(preview)

        with patch.object(web_app.task_manager, "create_batch") as create:
            create.return_value = {"id": "batch", "total": 2, "download_dir": "/tmp/downloads"}
            response = self.client.post(
                "/api/download",
                json={
                    "preview_id": preview.id,
                    "selected_entry_ids": ["2:p2", "1:p1"],
                    "media_type": "video",
                },
            )

        self.assertEqual(response.status_code, 200)
        seeds = create.call_args.args[0]
        self.assertEqual([seed.title for seed in seeds], ["P2", "P1"])
        self.assertEqual([seed.position for seed in seeds], [2, 1])

    def test_batch_status_and_operation_not_found_are_structured(self):
        with patch.object(
            web_app.task_manager,
            "snapshot",
            side_effect=KeyError("missing"),
        ):
            response = self.client.get("/api/batch/missing")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.get_json()["error_code"], "BATCH_NOT_FOUND")

        with patch.object(
            web_app.task_manager,
            "retry",
            side_effect=KeyError("missing"),
        ):
            response = self.client.post(
                "/api/batch/missing/task/missing/retry"
            )
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.get_json()["error_code"], "TASK_NOT_FOUND")

if __name__ == "__main__":
    unittest.main()
