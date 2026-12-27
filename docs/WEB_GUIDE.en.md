# Web user guide

This guide covers common operations, download formats, task statuses, and troubleshooting in the GTD — Generalized Transmedia Downloader web interface.

Use Python 3.10 or later and install the pinned direct dependency baseline in the [README](../README.en.md). To obtain upstream yt-dlp extractor fixes, follow its opt-in update instructions.

## Getting started

Once the project web server is running, visit [http://127.0.0.1:8233](http://127.0.0.1:8233) in your browser. You can submit video and audio tasks separately.

Use the **ZH / EN** switch at the top right to change languages. Your choice applies across all project pages and is remembered in this browser.

Use the moon / sun slider in the upper-right corner to switch themes. Dark is the default; light uses clean white and soft gray surfaces. Both keep Petronas green accents. Your theme preference is independent of language, remembered in this browser, and shared across pages and tabs.

> The web interface and system folder picker are intended for the local desktop session running this project. The browser does not read or upload arbitrary local folder contents.

## Download workflow

1. To download video, paste links or platform share text into **Best-quality video**; for audio only, use **Best-quality audio**. Put each link on its own line; the corner of the box shows how many of the 20 available lines you have used. Press Ctrl / ⌘ + Enter in the box to start downloading.
2. Audio options are **MP3 V0**, **Source FLAC**, **Original audio**, and **WAV PCM**. WAV files are larger and do not improve source quality. Source FLAC automatically falls back to MP3 V0 when the platform does not provide FLAC.
3. Under **Download location**, enter a path or click **Choose folder** to open the Windows/macOS system picker. Leave it blank to use the default `downloads/` shown on the page.
4. The dropdown beside the download location keeps the last 3 folders successfully used in this browser. Duplicate paths are removed, with the most recently used path first.
5. Single items are submitted directly. Playlists, collections, and multipart videos first open a preview panel. You can select up to 100 items at a time.
6. After submitting, the page scrolls to the task area and the box clears, ready for the next batch. You can keep submitting while earlier batches download: a card is busy only while its own links are being read or sent. Every running batch stays listed, newest first, and the task header counts active and queued tasks across all of them beside the parallel limit. Each task shows a progress bar, speed, estimated time remaining, processing stage, output specifications, and save path (one click selects the whole path).

## File organization

Open the output options and choose **Organize files**. Group by creator, collection or platform. Single links without a collection use the creator. Save this choice in a preset. Use the filename template for the name within the folder, for example `{index} {title} [{quality}]`. GTD adds the extension and numbers collisions.

## Clips and standalone subtitles

1. Paste an on-demand link. Open **Quality, clips, subtitles and presets** or **Clips, naming and presets** and choose **Download a clip**. Enter seconds, `MM:SS` or `HH:MM:SS` such as `00:05.2` to `00:12.5`. Choose **Inspect link** to see source chapters when available.
2. All selected items use the same range. It clears after all inputs are submitted. Clips use standard mode and cuts may vary slightly. Live streams and ranges beyond a known duration are unsupported.
3. For captions alone, check **Export SRT only** in the video options. Choose **Inspect link**, select a language and optionally add a second to create one bilingual SRT. Automatic tracks are labeled. Clipped subtitles use the start of the clip as time zero.

## Video, audio, and output files

- Video downloads select the highest-quality video and audio streams available from the platform, then use FFmpeg to merge them into MP4, or MKV when subtitles or danmaku are enabled.
- MP3 V0 selects the highest-quality source audio and uses FFmpeg to convert it at the highest VBR quality.
- Source FLAC produces FLAC only when the platform actually provides it. It does not disguise AAC or Opus as lossless audio.
- Original audio preserves the source codec and corresponding file extension. WAV is decoded PCM: it takes more space without improving source quality.
- MP3, FLAC, and some containers that support cover art attempt to embed the video thumbnail. WebM and WAV are output normally without embedded cover art.
- Repeated downloads do not overwrite existing files. New files receive incrementing suffixes such as `(2)` and `(3)`.

### Subtitles and Bilibili danmaku

Up to 24 manual tracks and 8 automatic tracks (original language, Chinese and English) are selected. Up to 20,000 ordinary scrolling/reverse/top/bottom comments are supported; advanced scripted danmaku is not. If MKV remuxing fails, the original video is retained and a warning is shown.

The video panel offers **Download subtitles**, **Include automatic captions**, and an independent **Bilibili danmaku** option, all off by default. Enable subtitles before selecting automatic captions. Any enabled option switches output to **MKV**. Subtitles and danmaku are separate tracks you can disable or select through **IINA → Subtitles** (one selected at a time). With all options off, output remains MP4. Audio downloads do not use these options.

Only subtitles actually offered by the source and accessible with your current login permissions can be downloaded; availability is not guaranteed. Automatic captions may contain recognition errors. Danmaku applies only to Bilibili and is converted into an ASS track. Text already burned into the video cannot be extracted. Completed results report track status and retrieval warnings; successful video download does not guarantee available subtitles.

## Download locations and history

- Blank field: save to the project's default `downloads/` folder.
- Manual entry: enter a Windows or macOS folder path that can be created and written to.
- System picker: click **Choose folder** to select a folder on the computer running the web server.
- Recent locations: a path is recorded only after a download request is successfully submitted. Canceled selections, invalid paths, and failed submissions do not update history.
- Recent download locations are stored only in this browser's local storage and is never uploaded. Clearing site data also clears the history.
- Retrying or downloading again keeps the original task's download location; it does not automatically revert to the default folder.

## Task queue and actions

- All web batches share up to 3 worker slots, with at most 2 Bilibili tasks and 1 Instagram task running simultaneously (video and audio share this limit).
- **Pause** a queued item or let a standard download stop at its next checkpoint. Use **Move up** or **Move down** within a batch. Choose **Resume** to start that item again.
- **Cancel**: queued tasks are canceled immediately; standard downloads stop at the next safe checkpoint.
- **Retry**: failed or canceled tasks rejoin the same queue, keeping a record of every attempt.
- **Retry all failed tasks**: resubmit only failed tasks that can be retried.
- **Redownload**: create a new task for a completed download, preserving the original file.
- Task history is saved locally in `state/tasks.sqlite3` (override with the `GTD_HISTORY_PATH` environment variable), including source URLs, output paths, and task results, but excluding cookie files and downloader internals. GTD prunes the oldest finished batches above the 100-batch limit and retains active and paused work. Refreshing shows recoverable batches and leaves background tasks running. Use Task history to open other batches. An interrupted attempt keeps its `INTERRUPTED` record. Select **Resume** to start a fresh transfer with the previous settings. Completed files stay in place.

## Bilibili turbo mode

- Turbo mode requires `aria2c` on the system or in the project. The switch is disabled automatically when it is unavailable.
- This mode applies only to Bilibili. YouTube and Instagram do not use aria2c.
- Selected streams larger than 50 MiB may be tested with small sample downloads across up to 4 HTTPS CDN hosts returned by Bilibili.
- Once a task becomes non-interruptible, the cancel button is unavailable. Wait for the task to finish.
- If aria2c fails or a CDN returns `HTTP 403` / `HTTP 412`, the project automatically falls back to standard mode or the original CDN.
- Acceleration does not bypass platform permissions, anti-abuse controls, or rate limits. Actual speed still depends on region, network routing, and CDN load.

## Supported links

| Platform | Common supported pages |
|---|---|
| YouTube | Standard videos, short links, Shorts, live streams/replays, embedded videos, YouTube Music, playlists |
| Instagram | Reels, video posts, IGTV, unexpired Stories accessible to the current account |
| Bilibili | BV, av, mobile video pages, specific parts, multipart videos, list, medialist, creator collections, b23.tv short links |

Whether playlists, collections, or multipart videos can be expanded depends on public availability, yt-dlp support, and current cookie permissions. The tool does not bypass DRM, additional service APIs, or account access restrictions.

## Login-protected content and cookies

Public content usually does not require cookies. For private content, age-restricted content, or content that explicitly requires login, your account must already have access. Place a Netscape-format cookie file in the project root:

| Platform | Filename |
|---|---|
| YouTube | `youtube_cookies.txt` |
| Instagram | `instagram_cookies.txt` |
| Bilibili | `bilibili_cookies.txt` |

The open-source extension **Get cookies.txt LOCALLY** is recommended. Install it only from an official page:

- [Chrome / Edge installation page](https://chromewebstore.google.com/detail/get-cookiestxt-locally/cclelndahbckbenkjhflpdbgdldlbecc)
- [Firefox installation page](https://addons.mozilla.org/en-US/firefox/addon/get-cookies-txt-locally/)
- [Source code and privacy information](https://github.com/kairi003/Get-cookies.txt-LOCALLY)

Export only the current platform's domain, select Netscape format, and confirm that the first line contains `# Netscape HTTP Cookie File`. Save the file in the project root using the filename above, then restart the web server and refresh the page.

> Cookie files are login credentials. Do not upload, share, screenshot, commit them to Git, or paste them into chats, issues, or logs.

## Troubleshooting

| Problem | What to do |
|---|---|
| Page will not open | Confirm the web server is running, then visit `http://127.0.0.1:8233` |
| FFmpeg not detected | Install FFmpeg, add it to the system PATH, reopen your terminal, and restart the web server |
| aria2c not detected | Standard mode still works; restart the web server after installing aria2c |
| HTTP 403 or login required | Confirm your browser account can play the content, then update the platform's cookies |
| HTTP 429 | Requests are too frequent; pause and try again later |
| Bilibili HTTP 412 | Reduce request frequency and retry later; also update Bilibili cookies for login-protected content |
| Network timeout | Check your direct internet connection and source availability, then retry |
| Download has no audio or cannot be merged | Confirm FFmpeg is installed and can be found by the project |
| Folder is not writable | Choose a folder writable by your user account; avoid protected Windows system folders |
| Garbled progress text or outdated styling | Restart the web server and hard-refresh the page with `Ctrl+F5` |

## Authorized use

This tool is only for downloading video or audio you own, are authorized to use, or the platform permits you to download. Follow the terms of service of YouTube, Instagram, and Bilibili, and applicable local laws. Do not use it to bypass DRM or access controls, or to download content you have no right to use.

## Local media tools

Choose **Extract audio, compress or trim** on the home page or visit `/extract-audio`. Select or drop a video. The browser uploads it to the computer running GTD. The 2 GiB per-file limit applies to Web uploads. Supported containers include MP4/MOV, MKV/WebM, AVI, MPEG-TS/MPEG, FLV, ASF and Ogg.

- **Extract audio** uses the default track or the first track if none is marked as default. Keep its original encoding or convert to MP3 V0.
- **Edit video & tracks → Video** lets you preview frames and set start and end points. Choose a ratio and drag the crop, nudge it with the arrow keys or enter even pixel values for width, height, X and Y. Choose compression, maximum height and audio tracks, then export an MP4. The size estimate changes with your settings. The encoded size may differ.
- **Edit video & tracks → Audio** exports up to 100 selected tracks as separate files. Original audio copies packets, so cut points can vary slightly. AAC normally uses M4A. Multichannel audio is mixed down to stereo for MP3.

Upload and processing progress appear separately. Cancel or retry individual tasks. Results are saved to the server's `downloads` folder and can be downloaded one by one. Repeated exports use numbered names and leave the input intact. Exports omit chapters, subtitles and attachments.

GTD stages uploads in `state/audio_uploads` for 24 hours, up to 8 GiB or 256 files. Startup, another upload or refreshing export history clears expired copies outside the active queue. Upload the file again to retry after expiration. Completed outputs remain available.

## Network connection

GTD now uses **direct connections** for downloads, collection previews, subtitles/danmaku and Bilibili turbo mode. At startup it clears `HTTP_PROXY`, `HTTPS_PROXY`, `ALL_PROXY`, and `FTP_PROXY` (including lowercase variants) only within its own process and sets `NO_PROXY=*`, so FFmpeg and aria2 do not inherit stale local proxy addresses. System settings, shell configuration files and other apps remain unchanged. Restart an already running GTD service after updating. This does not disable a system VPN or transparent proxy, or guarantee that every source is reachable.
