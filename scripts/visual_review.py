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
from test_desktop_workspace import BRIDGE, BULK_BRIDGE, RICH_BRIDGE, MIXED_PREVIEW, SUPPORT_BRIDGE, DesktopWorkspaceTest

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


def desktop_scene(page, scene):
    page.goto("https://gtd.test/")
    page.locator("#status-dot[data-connection=ready]").wait_for()
    if scene == "empty":
        page.locator(".hero-empty").wait_for()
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
        page.locator(".output-body").evaluate("el => el.scrollTop = " + ("el.scrollHeight" if scene == "naming" else "0"))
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
            page.evaluate("""window.releases = {app:{current:'0.3.0',status:'limited'},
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
    if scene == "file":
        page.locator("#composer-from-file").click()
        page.locator("#composer-file").wait_for()
        return
    if scene == "collection":
        page.locator("#composer-links").fill("https://youtube.test/watch?list=demo")
        page.locator("#composer-submit").click()
        page.locator("#collection[open]").wait_for()
        return
    page.locator(".task-row").first.wait_for()
    if scene == "bulk":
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
            page.goto("https://web.test" + path)
            page.locator("main").first.wait_for()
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
            bridge = BRIDGE if scene in ("empty", "file", "collection", "cookies", "recheck", "mixed", "about", "updates",
                                         "offline", "formats", "preset", "naming") else RICH_BRIDGE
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
        page.screenshot(path=output / (name + ".png"), full_page=bool(path) and not modal, animations="disabled")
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
                            "details", "selection", "file", "batches", "settings", "collection", "mixed",
                            "diagnostics", "updates", "offline", "about", "formats", "preset", "naming"])
    scenes.update(web="/", extract="/extract-audio", webmixed="/", webvideo="/", webaudio="/")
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
