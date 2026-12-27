# GTD desktop development

Build each target on its native OS. macOS builds require Apple Silicon, macOS 13.5 or later, and the Xcode command-line tools. Windows builds require x64 Windows, Visual Studio Build Tools with the Desktop development with C++ workload and Windows SDK, Microsoft Edge WebView2, and MSYS2 with the UCRT64 toolchain. Both require CPython 3.14, Node.js 24, and stable Rust. Use the python.org universal2 installer on macOS so the Python libraries support the declared macOS deployment target. Use native x64 Python on Windows.

## Build on macOS

From the repository root in an active Python 3.14 virtual environment:

```sh
python -m pip install -r desktop/requirements-build.txt
bash desktop/scripts/build_media.sh
python desktop/scripts/stage_runtime.py
cd desktop
npx --yes --package @tauri-apps/cli@2.12.4 tauri build --target aarch64-apple-darwin --bundles app,dmg -- --locked
cd ..
python desktop/scripts/package_release.py
```

The build produces `GTD.app` and the DMG under `desktop/src-tauri/target/aarch64-apple-darwin/release/bundle`. The last command verifies the packages and writes the distributable DMG, app ZIP, matching media sources, and checksums to `desktop/build/dist`.

## Build on Windows

From the project root in the **MSYS2 UCRT64** shell:

```sh
pacman -S --needed curl make diffutils mingw-w64-ucrt-x86_64-gcc mingw-w64-ucrt-x86_64-nasm mingw-w64-ucrt-x86_64-pkgconf
bash desktop/scripts/build_media.sh
```

Then open PowerShell in the project root with an active Python 3.14 virtual environment:

```powershell
python -m pip install -r desktop/requirements-build.txt
python desktop/scripts/stage_runtime.py
Set-Location desktop
npx --yes --package @tauri-apps/cli@2.12.4 tauri build --target x86_64-pc-windows-msvc --bundles nsis -- --locked
Set-Location ..
python desktop/scripts/package_release.py
```

The NSIS installer is built under `desktop/src-tauri/target/x86_64-pc-windows-msvc/release/bundle/nsis`. The last command smoke-tests the portable app and writes the installer, portable ZIP, matching media sources, and checksums to `desktop/build/dist`. On a clean Windows test machine, add `--test-installer` to exercise silent NSIS installation, startup, and removal. CI performs that check on a fresh runner.

## Development and tests

The Tauri window serves the files in `desktop/ui` from its embedded origin. Rust forwards selected operations to the Python process on an OS-assigned loopback port. It hands the process a per-launch token over stdin and keeps the pipe open until exit. Both the direct Web interface and CLI continue to use the same download modules. Desktop task state is stored separately from a source checkout.

After staging the runtime, launch the debug window with `npx --yes --package @tauri-apps/cli@2.12.4 tauri dev` from `desktop`. For rapid Python development, set `GTD_DEV_PYTHON` to the absolute path of a virtual environment's Python executable and create an empty `desktop/src-tauri/runtime` before invoking the debug command. This mode uses the source backend and media tools on `PATH`. Production packages require the bundled runtime.

```sh
python -m unittest discover -s tests -p 'test_*.py'
python -m pip install -r requirements-dev.txt
python -m playwright install chromium
python -m unittest discover -s tests/browser -p 'test_*.py'
cargo test --locked --manifest-path desktop/src-tauri/Cargo.toml
```

The native executable supports `--smoke-test`. It initializes the WebView, starts the packaged backend, checks the app and engine versions, probes the bundled tools and output folder, tests expired-cookie rejection, registers the tray menu, closes the window, extracts MP3 from a generated video, verifies the hidden queue and indexed file, then shuts down. The package collector invokes it with a minimal system `PATH` and a temporary profile that includes Unicode and spaces. Platform downloads can be checked separately against public URLs or with user-provided cookies in Settings.

`tests/test_desktop_transfer.py` uses a temporary loopback HTTP server and a generated silent video. Only site metadata is substituted. The test exercises real yt-dlp transfers, output verification, missing files and repeat detection. The update checker is manual. Its tests substitute GitHub responses, and package smoke tests do not contact GitHub.

## Desktop UI

`desktop/ui` is plain ES modules without a build step. The Tauri CSP only allows same-origin scripts and styles, and both WebViews (WKWebView on macOS 13.5+, WebView2 on Windows) load the files as they are.

- `store.js` holds the one state object. Change it through `update()`; every view re-renders once per microtask and skips work whose inputs did not change.
- `service.js` is the only module that talks to the host: boot, polling (`/api/batches` every second while work is active, every four seconds otherwise), the background loader that fetches each stored batch once, and task actions.
- `downloads.js` shows one list over every stored batch, scoped by the sidebar and searchable. `composer.js` (links, options, local media) and `collection.js` (the collection picker) add to it. `batches.js`, `feeds.js`, `catalog.js` and `settings.js` serve Batches, Subscriptions, Library and Settings.
- `tasks.js` (rows, details, row menus, selection bar), `menu.js` (accessible menus), `ui.js` (DOM helpers, motion, toasts) and `strings.js` (English and Chinese copy) are shared.
- Composer options and dismissed failures are per-viewer preferences in `localStorage` (`prefs.js`). Losing them changes nothing else; backend settings and data formats are untouched.

Animate only transform and opacity, keep hover styles behind `(hover: hover) and (pointer: fine)`, and avoid features WebKit 16.6 lacks, such as the popover API, CSS nesting and `@starting-style`.

## Local media tools

- `desktop/ui/media-tools.js` and its stylesheet power both Desktop and Web. The desktop editor receives a small JPEG via the authenticated `/api/desktop/media` route. Web accepts multipart uploads and opaque keys at `/api/extract-audio/inspect`. Only Desktop can resolve a local path. It stores a private, expiring reference and checks the file identity, size and modification time before preview and export.
- `local_media.py` validates the crop, trim range, quality and tracks and computes encoder targets. `local_audio.py` runs FFmpeg without a shell. One job writes one output. Video uses the platform H.264 encoder when available and can fall back to MPEG-4 Part 2. Video audio tracks use stereo AAC. Original audio export preserves the codec and channel count when the output container supports them.
- Rebuild FFmpeg and stage the runtime after a recipe change. The packaged smoke test probes a generated video, exports two distinct tracks and checks a cropped, muted clip. To test independently, run `python -m unittest discover -s tests -p 'test_local*.py'` and `python -m unittest discover -s tests/browser -p 'test_*.py'` from the repository root.

## Subscriptions and media library

- The production sidecar starts one subscription worker. The first successful read seeds `feed_seen`. A check reads at most 50 uploads or a playlist of up to 500 entries. It saves discoveries before submitting them through the existing task manager. Initial items never enqueue. Changes to the subscription invalidate a running check. Tests inject a reader and a clock value into `Subscriptions.check_due`.
- `DesktopHistory` extends the SQLite history store. The first launch indexes completed files from existing history. A new task result and its library entry commit together. Forgetting an item clears its metadata and keeps the ID to avoid reindexing. File status refreshes use the saved paths outside the transaction.
- Visible windows reuse the queue poll for the subscription badge. Closing a window hides it only after successfully registering the opt-in background menu. A native worker samples session counters every ten seconds. It can post counts while hidden when notifications are enabled. Quit shuts down the sidecar and preserves unfinished tasks for manual recovery.
- Rebuild with `desktop/scripts/build_media.sh` after changing the media recipe. Keep the FFmpeg libraries next to both executables. Staging trims local symbols from the macOS Node executable, copies the Python runtime once and maps repeated Rust notices to a single file per distinct text.

## Output profiles

`desktop/ui/output.js` edits a draft. The composer sends non-default choices in `output_options`. `POST /api/output-plan` validates a template against a local example or a selected, unexpired preview entry. Only explicit link inspection calls the extractor. Reusing a preview requires the same ordered input list. Stream URLs and extractor headers stay out of the format list and the saved settings.

`media_profile.py` applies quality limits and codec preferences to yt-dlp's existing selectors. `output_planning.py` estimates stream sizes and `file_naming.py` builds a single filename stem. The downloader writes a private working file and claims its final name after processing. The Rust smoke test checks the bundled planner and a preset settings round trip in a temporary profile. `tests/test_desktop_transfer.py` serves two local MP4 files and verifies that all three platform paths fetch only the selected resolution.

## Queue and media checks

- `TaskManager` keeps waiting work outside the executor, dispatches by persisted order subject to platform limits and commits a multi-batch queue edit in one SQLite transaction. A parent disconnect freezes the queue. Interrupted items and paused items both expose `can_resume`. Loading history never starts network work. Recovery reuses the options and output directory and starts at the beginning of the item.
- Desktop and Web share `desktop/ui/sections.js`. `media_sections.py` validates ranges and exposes only chapter metadata and language codes. The actual transfer resolves fresh source URLs. `subtitle_export.py` clips, rebases and merges selected text tracks into a UTF-8 SRT. No speech recognition model or extra JS framework ships with the app.
- Run `python -m unittest discover -s tests -p "test_sections.py"` and `python -m unittest discover -s tests -p "test_task_history.py"`. The release jobs run both against the staged tools. Native smoke tests also check the clip and bilingual SRT planner. Staging converts large PNG fallback covers to JPEG in the build directory and preserves the original artwork in the repository.

## GitHub Actions and versioning

The **Desktop packages** workflow supports manual dispatch from Actions. A manual run produces test artifacts for both architectures. A push of a tag matching `v*` runs the same builds and publishes a GitHub Release after both builds and smoke tests pass. Artifact checksums are verified before publication.

Keep the version in `src-tauri/tauri.conf.json` and `src-tauri/Cargo.toml` identical, refresh `Cargo.lock` using `cargo update --workspace` in `src-tauri`, and use the exact `v<version>` for a release tag. Optional release-specific notes go in `docs/releases/v<version>.md` at the repository root. GitHub also generates change notes. The workflow uses ad-hoc signing on macOS and distributes Windows packages unsigned.

[Third-party components and source archives](scripts/third-party.md)
