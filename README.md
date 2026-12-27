<p align="center">
  <img src="static/icons/character-icon-192x192.png" width="88" alt="GTD icon">
</p>

<h1 align="center">GTD</h1>

<p align="center"><strong>Generalized Transmedia Downloader</strong><br>Multi-platform media downloads and local video tools.</p>

<p align="center"><strong>English</strong> · <a href="README.zh-CN.md">简体中文</a></p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&amp;logoColor=white" alt="Python 3.10+">
  <img src="https://img.shields.io/badge/Interface-Desktop%20%2B%20Web%20%2B%20CLI-008C88" alt="Desktop, Web, and CLI">
  <img src="https://img.shields.io/badge/Language-中文%20%7C%20English-59636E" alt="Chinese and English">
</p>

Built on [yt-dlp](https://github.com/yt-dlp/yt-dlp), Flask, and FFmpeg, GTD brings YouTube, Instagram, and Bilibili downloads into one workflow. Manage batches, compress videos, crop clips and extract audio tracks on Desktop, Web or the command line.

[Desktop app](#desktop-app) · [Web and CLI setup](#quick-start) · [Full usage reference](docs/REFERENCE.en.md) · [Web user guide](docs/WEB_GUIDE.en.md) · [Report an issue](https://github.com/MarkYang44/GTD/issues)

## Desktop app

Get the package for your platform from [GitHub Releases](https://github.com/MarkYang44/GTD/releases). Each package includes Python, FFmpeg, ffprobe, Node.js, and aria2. Subscribe to channels, manage batches, find saved files and edit local videos.

| Platform | Install |
| --- | --- |
| Windows 10/11 x64 | Run the `windows-x64-setup.exe` installer. For portable use, extract the entire ZIP and keep `runtime` beside `gtd.exe`. The app uses Microsoft Edge WebView2. The installer can download it if needed. |
| macOS 13.5+ on Apple Silicon | Open the `macos-arm64.dmg` and drag GTD to Applications. The app ZIP contains the same `GTD.app`. |

Verify the download against `SHA256SUMS.txt`. Use `Get-FileHash -Algorithm SHA256 <file>` in Windows PowerShell or `shasum -a 256 <file>` in Terminal.

- Windows packages are unsigned. If SmartScreen intervenes, use **More info → Run anyway** where allowed, after checking the source and checksum.
- The macOS bundle is ad-hoc signed. If macOS blocks the first launch, attempt to open the app, then go to **System Settings → Privacy & Security → Open Anyway** after checking the source and checksum.

The default output folder is `Downloads/GTD`. Set a different folder, choose a theme and language, or import per-platform Netscape cookies in **Settings**. GTD copies imported cookies into its private application data. Desktop configuration, history, logs, and local media references live in `%LOCALAPPDATA%\com.markyang44.gtd` on Windows and `~/Library/Application Support/com.markyang44.gtd` on macOS. The portable package uses the same per-user data folder. The Web app and CLI still run from source and use their existing project directories.

Before previewing links, retrying, or downloading again, Desktop checks each platform once per request. It checks local expiration first, then sends relevant sign-in cookies only to the corresponding platform over HTTPS to verify the session. If verification fails or is inconclusive, you can continue for public content or cancel. Both Settings and the pre-download prompt verify new files before saving. If the platform is unavailable or rate-limits verification, GTD keeps the previous file. Choosing to continue without a file silences missing-file prompts for new links on that platform until restart. A valid session does not guarantee access to a specific video.

### Local media tools

Choose **From file → Media tools**, or use a video's menu in the Library. Desktop reads the selected file in place without uploading it or making a full copy. Exports leave the original untouched.

- **Video** — Scrub to preview a frame and set the start and end. Pick a crop ratio, drag or nudge with the arrow keys, or enter pixel coordinates. Choose compression, maximum height and one audio track, all tracks or silence. The MP4 size is an estimate. Re-encoding a low-bitrate source can increase its size.
- **Audio** — Choose tracks by language, title and channels. Save each in its original encoding or as MP3 V0. Use **Extract audio** for just the default track. Each output has its own progress, cancel and retry actions. Select the source again if it moves, changes or its reference expires.
- **CLI** — Run `--info` to check the one-based track numbers. The examples export a square clip with all audio tracks and separate MP3 files for tracks 1 and 3. Desktop and CLI can read files over 2 GiB.

```bash
python main.py --local movie.mp4 --info
python main.py --local movie.mp4 --video --clip 5 00:26 --crop 1:1 --height 720 --quality balanced --tracks all
python main.py --local movie.mp4 --tracks 1,3 --audio-format mp3 --output-dir exports
```

### Subscriptions, background mode and the library

1. In **Subscriptions → Subscribe**, paste a YouTube channel, Shorts tab or playlist, or a Bilibili space or collection. Choose a preset, folder and check interval. The first successful check records existing items. Review new items as they arrive, check now, pause, edit or unsubscribe.
2. **Auto-download** queues future additions and skips matching tasks already in the queue or history. GTD asks you to review more than 20 additions at once or a completely changed channel list. Items already awaiting review stay there. Each subscription keeps its own copy of the preset and folder.
3. Under **Settings**, enable **Keep running when the window closes** to continue downloads and scheduled checks in the background. Optional notifications show counts only. Open or quit GTD from the macOS menu bar or Windows system tray. Quitting stops checks until the next launch.
4. In **Library**, search files, creators or folders. Filter by source, type, favorites or availability. Sort by date, size or name. Click a filename for details or the folder icon to reveal it. Removing a library entry keeps the file and task history. GTD indexes only its own completed outputs, including those still in history when you upgrade.

You can follow up to 50 sources. Choose a 15-minute, hourly, 6-hour or daily interval. GTD checks the latest 50 channel uploads and supports playlists of up to 500 items. Long gaps between checks can miss older uploads. Checks use imported cookies for the corresponding platform. Check the subscription for sign-in or rate-limit errors. Instagram downloads still work by individual link.

### Queue recovery, clips and standalone subtitles

- **Recover the queue.** Pause a standard download or waiting item from its row, or select several tasks. Drag within the queued or paused group to change priority, or focus a row and use Alt/Option + ↑ or ↓. After restarting, open **Queue** and choose **Resume** or **Resume all**. GTD starts a fresh transfer of each selected item with its original options and folder. Finished files stay in place. An active aria2c transfer cannot be paused.
- **Save a clip.** Choose **Quality & clips** or **Clips & presets**, enable **Download a clip** and enter seconds, `MM:SS` or `HH:MM:SS` with up to three decimal places. Inspect the link to select a chapter if available. The range applies to each selected item and clears after successful submission. A saved preset can include a range. Live streams are unsupported. Stream copying can shift cuts slightly. Sources without seeking may transfer extra data.
- **Save subtitles separately.** Select **Subtitles** and open the SRT options. **Find subtitles** lists available tracks. Pick a language and optionally a second for one UTF-8 SRT. GTD uses source tracks, including labeled automatic captions, and does not download the video. A clipped SRT starts its clock at the clip boundary. Availability depends on the source and account.

### Quality, download presets and filename templates

Paste a link and press Enter to keep the usual best-quality download. For more control, click **Quality & clips** (or **Clips & presets** in audio mode) in the desktop composer. **Formats and chapters** reads available streams without adding a task. Select a source in a batch and expand **Available formats** to pick a common resolution and codec. **Apply** returns to the composer.

- Choose a short-edge limit from 144p to 4320p, including 720p, 1080p and 4K. Portrait and landscape videos use the same limit. GTD prefers the selected source codec (H.264, HEVC, VP9 or AV1) within that limit. It can use another available codec but never upscales or transcodes to meet a preference. A known lack of matching resolutions is flagged before download.
- Size estimates cover video and audio streams. Covers, subtitles, container overhead and platform changes can affect the saved file. Some playlist items have no format information until download.
- **Organize files** creates one subfolder per creator, collection or channel, or platform. Single links without a collection use the creator. Desktop and Web presets remember this choice. Small files use B or KiB.
- Use **Save as…** to save up to 24 named presets with format, tracks, turbo, folder and naming options. A preset can follow the default folder or use a custom one without changing Settings. Choose a preset and click **Edit…** to update, rename or remove it. The Web app stores its own presets in the current browser.
- Leave the template empty for the original names. Try `{index} {uploader} - {title} [{quality}]`. Supported fields are `{title}`, `{uploader}`, `{id}`, `{platform}`, `{date}`, `{index}`, `{quality}` and `{codec}`. Use a filename only, up to 120 characters. GTD adds the extension, cleans invalid characters and preserves existing files with numbered suffixes. Preview values may change when full metadata becomes available.

### Batch previews and troubleshooting

- Paste up to 20 lines on Desktop or Web. Failed inputs show their original number and reason. After submission, unresolved links stay in the box for retry. Previews display up to 1,000 items and accept up to 100 selections per batch.
- GTD compares source IDs and output options across the preview, queue and retained history. Active matches are disabled. Repeats and existing files start unchecked, but you can select them for another copy. Missing files start checked. Changing folders keeps the warning. Parts, carousel positions, audio formats and text track choices are compared separately.
- Open **Settings → About → Run diagnostics** or expand a failed task to check its specific folder. Local checks cover bundled tools, free space and write access. Review the report before copying. It excludes cookies, titles, URLs and paths. No report is uploaded.
- **Check for updates** contacts GitHub only on request. GTD and yt-dlp stable releases are checked separately. Download and verify the GTD package, then quit and replace the existing application. The engine ships with the desktop app.
- The CLI skips duplicate items in a submission, continues after an input fails to resolve, lists failed input numbers and returns a nonzero exit code for partial failures.

[Build and release instructions](desktop/README.md) · [Third-party components](desktop/scripts/third-party.md)

## See it in action

**Download workspace · Dark theme**

Separate video and audio inputs, selectable output formats, subtitles, and custom download folders.

![GTD download workspace in English, dark theme](docs/screenshots/download-workspace.en.jpg)

<details>
<summary><strong>Local video → MP3 · Light theme</strong></summary>

Upload a video, choose MP3 V0, and download the finished audio from the task list.

![GTD local audio extraction with a completed MP3 task in English, light theme](docs/screenshots/audio-extraction.en.jpg)

</details>

Screenshots show the current Web interface in an isolated local session. The extraction example uses a generated sample video and a real FFmpeg conversion; no personal media or account data is shown.

## Features

| Module | Capabilities |
| --- | --- |
| Multi-platform downloads | Mix YouTube, Instagram, and Bilibili URLs or share text; preview and select playlist, collection, and multipart entries |
| Video and audio | Select the highest available video and audio quality; MP4 video and MP3 V0, source FLAC, original audio, or WAV PCM; cover embedding with fallback artwork |
| Subtitles and danmaku | Export single or bilingual SRT files or package manual subtitles, automatic captions, and Bilibili comments as selectable MKV tracks |
| Task management | Progress, speed, time remaining, structured errors, pause, queue ordering, recovery, cancellation, retries, redownloads, and persistent history |
| Local media tools | Trim, crop and compress MP4 output or save selected audio tracks separately. Download each result |
| Interface and output | Shared Chinese/English and dark/light preferences; custom output folders with native macOS/Windows folder pickers |

All Web batches share up to **3 worker slots**, including local exports, with at most **2 Bilibili** downloads and **1 Instagram** download running at once. Each CLI batch uses the same concurrency limits. Select up to 100 items per batch; collection previews list up to the first 1,000 entries and report truncation.

## Quick start

### 1. Prepare your environment

| Dependency | Purpose |
| --- | --- |
| Python 3.11+ and pip | Run the Web service and CLI with current YouTube support. Python 3.10 uses a legacy extractor. |
| FFmpeg and ffprobe | Merge streams, inspect media, convert and extract audio |
| aria2c (optional) | Bilibili turbo mode; standard downloads work without it |
| Node.js 22 (development checks) | Run JavaScript regression harnesses |

On macOS, use an existing Homebrew installation to install media tools:

```bash
brew install ffmpeg
# Optional
brew install aria2
```

On Windows, install Python from [python.org](https://www.python.org/downloads/windows/). Follow the Windows links on the [FFmpeg download page](https://ffmpeg.org/download.html) to install a distribution containing `ffmpeg.exe` and `ffprobe.exe`, and add its `bin` directory to `PATH`. Open a new terminal and verify both commands:

```bash
ffmpeg -version
ffprobe -version
```

### 2. Get the source and install dependencies

```bash
git clone https://github.com/MarkYang44/GTD.git
cd GTD
```

macOS:

```bash
python3 -m venv venv
source venv/bin/activate
python -m pip install -r requirements.txt
```

Windows PowerShell:

```powershell
py -3 -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
```

On Windows, no activation or PowerShell execution-policy changes are needed. In the commands below, replace `python` with `.\venv\Scripts\python.exe` when the environment is not activated; the macOS equivalent is `venv/bin/python`.

[requirements.txt](requirements.txt) defines the direct dependency baseline. Pip resolves transitive dependencies for your OS and Python version. Install the complete file to include cover-art handling.

### 3. Start the Web interface

```bash
python app.py
```

Open **[http://127.0.0.1:8233](http://127.0.0.1:8233)** and paste one link per line into the video or audio panel. Collections open a selection panel before submission. Track progress after submitting. Output defaults to the project's `downloads/` folder, or select another directory in the interface. Press `Ctrl+C` in the terminal to stop the service.

> The service listens on `0.0.0.0:8233` by default and has no login protection. Devices that can reach the port on your local network can submit tasks and access results. Use a trusted network and do not expose the port to the internet. When accessed remotely, the folder picker operates on the computer running the service.

## Command-line usage

Start interactive mode to choose video or audio, an output folder, and download URLs:

```bash
python main.py
```

Or supply arguments directly. Replace the placeholder URLs below with your targets:

```bash
# Download video; append more URLs to submit a mixed batch
python main.py "https://www.youtube.com/watch?v=VIDEO_ID"

# Inspect available streams without downloading, then choose a limit, codec and name
python main.py --list-formats "https://www.youtube.com/watch?v=VIDEO_ID"
python main.py --quality 1080p --codec h264 --organize author --name-template "{index} {title} [{quality}]" "https://www.youtube.com/watch?v=VIDEO_ID"

# Save one range or a two-language SRT. --list-formats also shows chapters and languages.
python main.py --clip 00:05.2 00:12.5 "https://www.youtube.com/watch?v=VIDEO_ID"
python main.py --subtitle-only --language en --secondary-language zh-hans "https://www.youtube.com/watch?v=VIDEO_ID"

# Audio formats: mp3 / flac / source / wav
python main.py --audio --audio-format mp3 "https://www.youtube.com/watch?v=VIDEO_ID"

# Explicit selection is required for playlists and multipart collections
python main.py --items 1-5 "https://www.youtube.com/playlist?list=PLAYLIST_ID"

# Video subtitles, automatic captions, and Bilibili danmaku
python main.py --subtitles --auto-subtitles --danmaku "https://www.bilibili.com/video/BV_ID"

# Optional Bilibili turbo mode, requiring aria2c
python main.py --turbo "https://www.bilibili.com/video/BV_ID"
```

Set an output directory with `--output-dir "path"`; `--download-dir` is an alias. Relative paths are resolved from the project root, and missing folders are created when possible. Quote URLs and paths containing spaces. `--items all` selects an entire collection within the 100-item batch limit. Argument mode starts downloading immediately.

CLI exit codes: `0` when all tasks succeed, `1` for any failure or no valid URLs, and `130` when the user interrupts interactive input.

## Output and availability

- **Video:** MP4 by default; enabling subtitles or danmaku switches to MKV with separate subtitle/ASS tracks. Only source-provided tracks accessible to your account can be downloaded. Burned-in text cannot be extracted.
- **Audio:** MP3 uses V0. `source` keeps the selected source codec, and `wav` decodes to PCM. `flac` uses actual source FLAC when available and otherwise falls back to MP3 V0. Conversion does not improve lossy source quality.
- **Web media tools** accept uploads up to 2 GiB per file. See the [Web guide](docs/WEB_GUIDE.en.md#local-media-tools) for supported containers, staging quotas, and cleanup rules.
- **File preservation:** Repeated downloads receive suffixes such as `(2)` and `(3)`. After a restart, resume unfinished tasks manually. A previous interrupted attempt retains its `INTERRUPTED` record.
- **Platform limits:** Availability depends on the source, account permissions, and yt-dlp support. Bilibili can select alternative CDNs supplied by the platform, and turbo failures can fall back to standard mode. Actual speed depends on network conditions and CDN routing.

## Data and privacy

| Location | Contents |
| --- | --- |
| `downloads/` or a custom folder | Downloads and local exports |
| `state/tasks.sqlite3` | Task history, source URLs, output paths, and results; override with `GTD_HISTORY_PATH` |
| `state/audio_uploads/` | Temporary Web uploads for local exports |
| `logs/downloader.jsonl` | Redacted event logs, rotating at 10 MiB with up to 5 backups |
| Browser local storage | Language, theme, recent folders |

For login-required content, place a Netscape-format `youtube_cookies.txt`, `instagram_cookies.txt`, or `bilibili_cookies.txt` in the project root. Platform-specific files take priority over the general `cookies.txt`. Follow the [cookie setup guide](docs/WEB_GUIDE.en.md#login-protected-content-and-cookies), then restart the service after replacing cookies.

Cookies are login credentials: do not upload or commit them. Task history and media can also contain personal information. Include only the necessary redacted log excerpt in an issue.

Downloads, collection previews, subtitles/danmaku, and turbo mode use **direct connections**. GTD clears proxy environment variables and sets `NO_PROXY=*` only within its own process. It does not change system, VPN, or shell settings; your network still needs access to the source.

## Troubleshooting

| Problem | Suggested action |
| --- | --- |
| Web page does not open | Confirm `python app.py` is running; inspect terminal errors and port 8233 conflicts |
| FFmpeg / ffprobe not found | Verify both tools are on `PATH`, open a new terminal, and restart GTD |
| Login required or `HTTP 403` | Check playback permissions in your browser, then refresh the platform's cookies |
| `HTTP 429` / Bilibili `HTTP 412` | Reduce request frequency and retry later; avoid repeated submissions |
| CDN disconnect / `NETWORK_CONNECTION_RESET` | If automatic fallback also fails, check direct connectivity and retry manually later |
| Extraction reports `NO_AUDIO` / `INPUT_EXPIRED` | Verify the video contains audio; upload again if the staged input expired |
| Upstream page changes break extraction | Consider the update channel below, then restart and retry |

The optional upstream update channel installs the moving yt-dlp main branch and may behave differently from the fixed baseline:

```bash
python -m pip install --upgrade --force-reinstall --no-cache-dir -r requirements-update.txt
# Restore the direct dependency baseline
python -m pip install --force-reinstall -r requirements.txt
```

## Development and verification

GTD uses Python, Flask/Jinja, and plain HTML/CSS/JavaScript, with no frontend build step. Web and CLI share the download core.

See the [architecture and safe refactoring guide](docs/ARCHITECTURE.md) for module boundaries, the application factory lifecycle, and compatibility contracts.

Before changing UI, read the [design guide](DESIGN.md), [tokens](design/tokens.json) and [GTD UI skill](.agents/skills/gtd-ui/SKILL.md). The visual review runs against the desktop frontend and Flask templates with temporary data. Install the browser dependencies below first.

```bash
python scripts/visual_review.py --output artifacts/visual/before
# Edit tokens and component styles, then regenerate and check
python scripts/visual_review.py --fix
```

Review `artifacts/visual/latest/index.html` at desktop, tablet and mobile widths. Fix layout defects in the source and rerun the review. The script rewrites only generated CSS blocks and annotated breakpoints. CI checks for drift and uploads screenshots and JSON results on both operating systems.

| Entry point / directory | Responsibility |
| --- | --- |
| `app.py` / `main.py` | Web / CLI entry points |
| `downloader.py` / `task_control.py` | Download core and task scheduling |
| `download_requests.py` / `web_runtime.py` | Request validation and per-application resource lifecycle |
| `download_options.py` / `bilibili_recovery.py` | Download configuration and CDN recovery policy |
| `local_media.py` / `local_audio.py` / `local_cli.py` / `audio_extract_routes.py` | Export planning, media processing, CLI and Web endpoints |
| `templates/` / `static/` | Page templates, styles, scripts, and assets |
| `tests/` / `.github/workflows/tests.yml` | Python, JavaScript, and browser regressions |

Run from the project root. JavaScript harnesses require Node.js 22; real audio tests require FFmpeg/ffprobe:

```bash
python -m unittest discover -s tests -p "test_*.py"

# Optional: full browser regression suite
python -m pip install -r requirements-dev.txt
python -m playwright install chromium
python -m unittest discover -s tests/browser -p "test_*.py"
```

The CI configuration covers macOS/Windows and Python 3.10/3.13. Platform download tests mock responses and do not verify live source connectivity or speed. Some media tests skip when FFmpeg/ffprobe are unavailable. Browser tests use a separate test service and temporary state directories.

## Responsible use and acknowledgments

Download only content you own, are authorized to use, or are permitted by the platform to download. Follow source terms and applicable laws. GTD does not bypass DRM, account permissions, or membership restrictions.

Thanks to [yt-dlp](https://github.com/yt-dlp/yt-dlp), [Flask](https://github.com/pallets/flask), [FFmpeg](https://ffmpeg.org/), [Mutagen](https://github.com/quodlibet/mutagen), and [aria2](https://github.com/aria2/aria2).

<p align="center">Designed by Mark Yang</p>
