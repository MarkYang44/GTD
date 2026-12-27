"""Render GTD's real templates and desktop modules with isolated, offline task data."""
import argparse
import html
import json
import os
from pathlib import Path
import sys
import tempfile
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests/browser")]
from scripts.design_tokens import sync
from test_desktop_workspace import (
    BRIDGE, BULK_BRIDGE, CATALOG_BRIDGE, MEDIA_SAMPLE, MIXED_PREVIEW, RECOVERY_BRIDGE, RICH_BRIDGE, SUPPORT_BRIDGE, DesktopWorkspaceTest,
)

SIZES = {"desktop": (1440, 900), "tablet": (768, 1024), "mobile": (390, 844)}
VARIANTS = [("light", "zh"), ("dark", "en")]
APP_VERSION = json.loads((ROOT / "desktop/src-tauri/tauri.conf.json").read_text(encoding="utf-8"))["version"]


def serve(route, client):
    url = urlsplit(route.request.url)
    if url.hostname == "web.test" and url.path == "/api/output-plan" and route.request.method == "POST":
        with client.post(url.path, json=route.request.post_data_json) as response:
            return route.fulfill(status=response.status_code, json=response.json)
    if route.request.method != "GET":
        return route.abort()
    if url.hostname == "gtd.test":
        return DesktopWorkspaceTest.serve_asset(route)
    if url.hostname != "web.test":
        return route.abort()
    if url.path in ("/api/batches", "/api/extract-audio/batches"):
        return route.fulfill(json={"batches": []})
    if url.path == "/api/capabilities":
        return route.fulfill(json={"folder_picker_available": True, "aria2c_available": True})
    if url.path.startswith("/api/"):
        return route.abort()
    with client.get(url.path) as response:
        route.fulfill(status=response.status_code, content_type=response.content_type, body=response.get_data())


FEEDS = ("subscriptions", "subscribe", "feedempty", "review")
LIBRARY = ("library", "libraryempty", "media")


EDITORS = ("crop", "trim", "tracks", "cropinvalid")


def editor_scene(page, scene):
    page.locator("#media-video").wait_for()
    page.fill("#media-start", "00:08.25")
    page.fill("#media-end", "00:47")
    if scene.endswith("tracks"):
        page.click("#media-audio")
        page.click("#media-all")
        target = "#media-track-list"
    else:
        page.select_option("#media-crop", "1:1")
        page.select_option("#media-limit", "720")
        target = "#media-custom"
        if scene == "cropinvalid":
            page.fill("#media-width", "1441")
    if scene == "trim" or scene == "webcrop":
        page.locator(".me-body").evaluate("el => el.scrollTop = 0")
    else:
        page.locator(target).evaluate("el => el.scrollIntoView({block:'center', behavior:'instant'})")


def desktop_scene(page, scene):
    page.goto("https://gtd.test/")
    page.locator("#status-dot[data-connection=ready]").wait_for()
    if scene in FEEDS + LIBRARY:
        view = "subscriptions" if scene in FEEDS else "library"
        if scene.endswith("empty"):
            page.evaluate("window.emptyCatalog = true")
        page.click(f'.sidebar [data-view="{view}"]')
        if scene.endswith("empty"):
            page.wait_for_selector(".catalog .empty-state")
            return
        page.wait_for_selector(".catalog-row")
        if scene == "subscribe":
            page.click("#add-feed")
            page.fill("#feed-url", "https://www.youtube.com/@CoastalStudio")
            page.check("#feed-auto")
        elif scene == "review":
            page.click(".feed-review summary")
            page.locator(".feed-choices input").first.check()
        elif scene == "media":
            page.fill("#library-search", "Morning tide")
            page.locator("#media-list .catalog-copy").first.click()
        return
    if scene == "background":
        page.click('.sidebar [data-view="settings"]')
        page.check("#background")
        page.check("#notifications")
        return
    if scene == "empty":
        page.locator(".hero-empty").wait_for()
        return
    if scene in ("clip", "subtitles", "organize"):
        page.fill("#composer-links", "https://youtube.test/walk")
        if scene == "subtitles":
            page.click('#composer-media label:has([value="subtitle"])')
        page.click("#composer-output")
        page.click("#output-inspect")
        page.wait_for_selector('[data-part="chapter"] option[value="1"]', state="attached")
        if scene == "organize":
            page.select_option('[data-part="organize"]', "collection")
        elif scene == "clip":
            page.check('[data-part="clip"]')
            page.select_option('[data-part="chapter"]', "1")
        else:
            page.select_option('[data-part="language"]', "en")
            page.select_option('[data-part="secondary"]', "zh-hans")
        page.wait_for_selector("#output-apply:enabled")
        page.locator("#output-section").evaluate("el => el.scrollIntoView({block:'center'})")
        return
    if scene in ("formats", "preset", "naming"):
        page.fill("#composer-links", "https://youtube.test/watch?list=demo")
        page.click("#composer-output")
        page.select_option("#output-quality", "1080p")
        page.select_option("#output-codec", "h264")
        page.fill("#output-template", "{index} {uploader} – {title} [{quality}]")
        page.click("#output-inspect")
        page.wait_for_selector("#output-estimate")
        if scene == "formats":
            page.click("#output-variants summary")
            page.locator("#output-rows .output-variant").first.wait_for()
        elif scene == "preset":
            page.click("#preset-new")
            page.fill("#preset-name", "旅行影像归档 · 长途骑行与城市漫游 · 保留字幕及拍摄日期 · 1080p")
            page.click("#preset-save")
            page.wait_for_selector("#preset-status")
        else:
            page.select_option("#output-format", "mp3")
            page.click("#output-more summary")
            page.click("#output-choose")
            page.wait_for_selector("#output-default")
            page.fill("#output-template", "{title}/invalid")
            page.wait_for_selector("#output-error")
        page.locator("#output-dialog .output-body").evaluate("el => el.scrollTop = " + ("el.scrollHeight" if scene == "naming" else "0"))
        return
    if scene == "mixed":
        page.evaluate("value => {window.previewResult = value}", MIXED_PREVIEW)
        page.locator("#composer-links").fill("\n".join(f"https://youtu.be/link{i}" for i in range(6)))
        page.locator("#composer-submit").click()
        page.locator("#collection[open]").wait_for()
        return
    if scene in ("updates", "offline", "about"):
        page.locator('.sidebar button[data-view="settings"]').click()
        if scene == "about":
            page.locator("#settings-about").evaluate("el => el.scrollIntoView({block:'center'})")
            return
        if scene == "offline":
            page.evaluate("""window.releases = {app:{current:'0.6.0',status:'limited'},
                engine:{current:'2026.12.12',status:'offline'}}""")
        page.locator("#check-updates").click()
        page.locator("#support-body .callout").first.wait_for()
        return
    if scene == "diagnostics":
        page.locator('.task-row[data-tone="failed"] .task-main').first.click()
        page.locator('[data-focus-key="diagnose"]:visible').first.click()
        page.locator(".report-list").wait_for()
        return
    if scene in ("cookies", "recheck"):
        page.evaluate("""window.cookieChecks = [
            {platform:'youtube', status:'expired'}, {platform:'instagram', status:'unknown'},
            {platform:'bilibili', status:'missing'}]""")
        page.locator("#composer-links").fill("https://youtu.be/abcdefghijk\nhttps://instagram.com/p/demo/\nhttps://b23.tv/demo")
        page.locator("#composer-submit").click()
        page.locator("#cookie-check[open]").wait_for()
        if scene == "recheck":
            page.locator(".session-row button").nth(1).press("Enter")
            page.locator("#cookie-check .session-message:not(:empty)").wait_for()
        return
    if scene == "replacement":
        page.locator('.sidebar button[data-view="settings"]').click()
        page.evaluate("window.rejectImport = 'expired'")
        row = page.locator('.cookie-row[data-platform="youtube"]')
        row.locator("button").first.click()
        row.locator(".callout").wait_for()
        row.evaluate("row => row.scrollIntoView({block:'center'})")
        return
    if scene == "file" or scene in EDITORS:
        page.locator("#composer-from-file").click()
        page.locator("#composer-file").wait_for()
        if scene in EDITORS:
            page.click("#composer-tools")
            editor_scene(page, scene)
        return
    if scene == "collection":
        page.locator("#composer-links").fill("https://youtube.test/watch?list=demo")
        page.locator("#composer-submit").click()
        page.locator("#collection[open]").wait_for()
        return
    page.locator(".task-row").first.wait_for()
    if scene == "recovery":
        page.locator('.task-row .task-main').filter(has_text="A day in the hills").click()
        page.locator(".task-details:visible").first.wait_for()
    elif scene == "bulk":
        page.locator("#downloads-search").fill("Bulk")
        page.locator("#downloads-list .group-check").check(force=True)
        page.locator("#downloads-selection").wait_for()
    elif scene == "selection":
        page.locator(".task-row .task-check").first.check(force=True)
        page.locator("#downloads-selection").wait_for()
    elif scene == "folders":
        page.locator("#composer-folder").click()
        page.locator(".folder-menu .menu-hint").first.wait_for()
    elif scene == "details":
        page.locator('.task-row[data-tone="failed"] .task-main').first.click()
        page.locator(".task-details:visible").first.wait_for()
    elif scene in ("settings", "batches"):
        page.locator(f'.sidebar button[data-view="{scene}"]').click()
        page.locator("#view-" + scene).wait_for()
        if scene == "batches":
            page.locator(".batch-item").first.click()
            page.locator("#batch-header").wait_for()


def render(browser, client, output, size, theme, lang, scene, path):
    width, height = SIZES[size]
    page = browser.new_page(viewport={"width": width, "height": height}, color_scheme=theme,
                            reduced_motion="reduce", has_touch=size != "desktop", locale="en-US")
    problems = []
    page.set_default_timeout(6000)
    page.on("pageerror", lambda error: problems.append(str(error)))
    page.route("**/*", lambda route: serve(route, client))
    name = f"{size}-{theme}-{lang}-{scene}"
    try:
        if path:
            page.add_init_script(f"localStorage.gtd_language_v1='{lang}'; localStorage.gtd_theme_v1='{theme}'")
            if scene == "webrecovery":
                batch = dict(id="a" * 32, media_type="video", total=2, paused=2, recoverable=2, all_done=True,
                             completed=0, failed=0, cancelled=0, created_at=1800000000)
                tasks = [dict(id=str(i), title=title, status="paused", can_cancel=True, can_resume=True,
                              can_move=True, queue_order=i, output_options={"start":"00:22","end":"00:59"})
                         for i, title in enumerate(("Lakeside garden · Autumn", "Kyoto Walk"), 1)]
                page.route("**/api/batches", lambda route: route.fulfill(json={"batches": [batch]}))
                page.route("**/api/batch/*", lambda route: route.fulfill(json=dict(batch, tasks=tasks)))
            page.goto("https://web.test" + path)
            page.locator("main").first.wait_for()
            if scene in ("webcrop", "webtracks"):
                page.evaluate(MEDIA_SAMPLE)
                sample = page.evaluate("window.mediaSample()")
                page.route("**/api/extract-audio/inspect", lambda route: route.fulfill(json=sample))
                page.set_input_files("#video-file", {"name":"Sunset · 海边散步.mp4", "mimeType":"video/mp4", "buffer":b"sample"})
                page.click("#extract-editor")
                editor_scene(page, scene)
            if scene in ("guide", "toolguide"):
                titles = ("截取片段与单独下载字幕", "Clips and standalone subtitles") if scene == "guide" else ("本地媒体工具", "Local media tools")
                title = titles[0 if lang == "zh" else 1]
                heading = page.get_by_role("heading", name=title)
                heading.wait_for()
                heading.evaluate("el => el.scrollIntoView({block:'center',behavior:'instant'})")
            if scene == "webrecovery":
                page.locator(".task-list li").first.wait_for()
            if scene in ("webclip", "websrt"):
                page.fill("#videoUrls", "https://youtube.test/walk")
                page.click("#videoOpenOutput")
                fields = page.locator("#videoSections")
                if scene == "webclip":
                    fields.locator('[data-part="organize"]').select_option("author")
                    fields.locator('[data-part="clip"]').check()
                    fields.locator('[data-part="start"]').fill("00:12.5")
                    fields.locator('[data-part="end"]').fill("01:12.75")
                else:
                    page.check("#videoSrt")
                    fields.locator('[data-part="language"]').select_option("en")
                    fields.locator('[data-part="secondary"]').select_option("zh-hans")
                page.wait_for_selector("#videoApply:enabled")
                fields.evaluate("el => el.scrollIntoView({block:'center'})")
            if scene in ("webvideo", "webaudio"):
                kind = "video" if scene == "webvideo" else "audio"
                page.click("#" + kind + "OpenOutput")
                if kind == "video":
                    page.select_option("#videoQuality", "1080p")
                    page.select_option("#videoCodec", "h264")
                page.fill("#" + kind + "Template", "{index} {uploader} – {title}")
                page.fill("#" + kind + "PresetName", "Studio")
                page.click("#" + kind + "PresetSave")
                page.wait_for_selector("#" + kind + "PresetStatus")
                page.locator("#" + kind + "OutputFields").evaluate("el => el.scrollTop = 0")
            if scene == "webmixed":
                page.route("**/api/preview", lambda route: route.fulfill(json=MIXED_PREVIEW))
                page.locator("#videoUrls").fill("\n".join(f"https://youtu.be/link{i}" for i in range(6)))
                page.locator("#videoDownloadButton").click()
                page.locator("#collectionPreviewList").wait_for()
                page.locator("#collectionPreview").evaluate("el => el.scrollIntoView({block:'start',behavior:'instant'})")
        else:
            bridge = BRIDGE if scene in (*EDITORS, "empty", "file", "collection", "cookies", "recheck", "mixed", "about", "updates",
                                         "offline", "formats", "preset", "naming", "clip", "subtitles") else RICH_BRIDGE
            if scene in FEEDS + LIBRARY + ("background", "organize"):
                bridge = CATALOG_BRIDGE
            if scene == "recovery":
                bridge = RECOVERY_BRIDGE
            if scene in ("updates", "offline", "diagnostics"):
                bridge += SUPPORT_BRIDGE
            if scene == "replacement":
                bridge = BRIDGE.replace("cookies: {youtube: false}", "cookies: {youtube: true}")
            elif scene == "bulk":
                bridge = BULK_BRIDGE
            bridge = bridge.replace("theme: 'dark', language: 'en'", f"theme: '{theme}', language: '{lang}'")
            bridge = bridge.replace("'9.8.7'", f"'{APP_VERSION}'")
            bridge = bridge.replace("Running clip", "Studio • 旅途记录 — 4K / Episode 01")
            if scene in ("formats", "preset", "naming"):
                bridge = bridge.replace('<img src="evil"> First item', 'Kyoto Walk')
            bridge = bridge.replace("Locked clip", "Winter field recording · " + "long-title-" * 9)
            bridge = bridge.replace("/media/Music", "/Volumes/Archive/Field recordings/旅行素材/Recordings")
            page.add_init_script(bridge)
            desktop_scene(page, scene)
        page.evaluate("document.fonts.ready")
        page.evaluate("""() => Promise.allSettled(document.getAnimations()
            .filter(a => a.effect.getTiming().iterations !== Infinity && a.playState === "running")
            .map(a => a.finished))""")
        page.evaluate("() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))")
        actual = page.locator("html").get_attribute("data-theme")
        if actual != theme:
            problems.append(f"expected {theme}, found {actual}")
        language = page.locator("html").get_attribute("data-guide-language" if path else "lang")
        if not language or language.split("-")[0] != lang:
            problems.append(f"expected language {lang}, found {language}")
        problems.extend(page.evaluate((ROOT / "scripts/visual_checks.js").read_text(encoding="utf-8")))
    except Exception as exc:
        problems.append(str(exc)[:320])
    finally:
        # A modal and its backdrop are viewport-sized. Capture the whole document on the regular web pages.
        modal = page.locator("dialog[open]").count() > 0
        page.screenshot(path=output / (name + ".png"), full_page=bool(path) and not modal and scene not in ("guide", "toolguide"), animations="disabled")
        page.close()
    if problems:
        print(name, *problems[:5], sep=" | ", flush=True)
    return dict(name=name, width=width, height=height, issues=problems)


def report(output, results):
    (output / "report.json").write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    cards = []
    for row in results:
        name = html.escape(row["name"])
        issues = html.escape(" · ".join(row["issues"]))
        cards.append(f'<article><a href="{name}.png">{name}<img src="{name}.png"></a>'
                     f'<strong>{issues}</strong></article>')
    (output / "index.html").write_text(
        '<!doctype html><meta charset="utf-8"><title>GTD visual review</title>'
        '<style>body{font:14px system-ui;margin:24px;background:#edf4f2;color:#16342b}'
        'main{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(320px,100%),1fr));gap:20px}'
        'a{color:inherit}img{display:block;width:100%;height:460px;object-fit:contain;object-position:top;'
        'margin-top:12px}strong{color:#9b1e3a;overflow-wrap:anywhere}</style>'
        '<h1>GTD visual review</h1><main>' + ''.join(cards) + '</main>', encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "artifacts/visual/latest")
    parser.add_argument("--fix", action="store_true", help="Regenerate managed token blocks before rendering")
    parser.add_argument("--web-path", action="append", default=[], help="Additional local Flask route to inspect")
    args = parser.parse_args()
    if not sync(args.fix):
        parser.error("Regenerate design tokens with --fix before reviewing")
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    scenes = dict.fromkeys(["cookies", "recheck", "replacement", "bulk", "empty", "downloads", "folders",
                            "details", "selection", "file", *EDITORS, "batches", "settings", "collection", "mixed",
                            "diagnostics", "updates", "offline", "about", "formats", "preset", "naming",
                            "clip", "subtitles", "recovery", *FEEDS, *LIBRARY, "background", "organize"])
    scenes.update(webcrop="/extract-audio", webtracks="/extract-audio",
                  web="/", extract="/extract-audio", webmixed="/", webvideo="/", webaudio="/",
                  webclip="/", websrt="/", webrecovery="/", guide="/guide", toolguide="/guide")
    for i, path in enumerate(args.web_path):
        if not path.startswith("/") or path.startswith("//"):
            parser.error("Expected a local route")
        scenes[f"extra-{i}"] = path
    results = []
    with tempfile.TemporaryDirectory() as directory, sync_playwright() as pw:
        os.environ["GTD_HISTORY_PATH"] = str(Path(directory) / "history.db")
        os.environ["GTD_UPLOAD_ROOT"] = directory
        from app import app, task_manager
        browser = pw.chromium.launch(args=["--disable-gpu"], executable_path=os.environ.get("GTD_TEST_CHROMIUM"))
        try:
            client = app.test_client()
            for theme, lang in VARIANTS:
                for scene, path in scenes.items():
                    for size in SIZES:
                        results.append(render(browser, client, output, size, theme, lang, scene, path))
        finally:
            browser.close()
            task_manager.shutdown()
            report(output, results)
    failed = sum(bool(r["issues"]) for r in results)
    print(f"{len(results)} screenshots, {failed} with issues. {output / 'index.html'}")
    return int(bool(failed))


if __name__ == "__main__":
    sys.exit(main())
