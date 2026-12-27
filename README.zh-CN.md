<p align="center">
  <img src="static/icons/character-icon-192x192.png" width="88" alt="GTD 图标">
</p>

<h1 align="center">GTD</h1>

<p align="center"><strong>Generalized Transmedia Downloader</strong><br>多平台媒体批量下载与本地视频处理。</p>

<p align="center"><strong>简体中文</strong> · <a href="README.md">English</a></p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&amp;logoColor=white" alt="Python 3.10+">
  <img src="https://img.shields.io/badge/Interface-Desktop%20%2B%20Web%20%2B%20CLI-008C88" alt="桌面端、Web 与 CLI">
  <img src="https://img.shields.io/badge/Language-中文%20%7C%20English-59636E" alt="中文与 English">
</p>

GTD 基于 [yt-dlp](https://github.com/yt-dlp/yt-dlp)、Flask 和 FFmpeg，为 YouTube、Instagram 与 Bilibili 提供统一的批量下载流程。可在桌面端、浏览器和命令行批量下载、压缩视频、裁剪片段和提取多条音轨。

[桌面客户端](#桌面客户端) · [Web 和 CLI 快速开始](#快速开始) · [完整使用参考](docs/REFERENCE.md) · [网页使用指南](docs/WEB_GUIDE.md) · [问题反馈](https://github.com/MarkYang44/GTD/issues)

## 桌面客户端

可从 [GitHub Releases](https://github.com/MarkYang44/GTD/releases) 获取对应平台的安装包。客户端已内置 Python、FFmpeg、ffprobe、Node.js 和 aria2，支持订阅、批量下载、素材管理和本地视频处理。

| 平台 | 安装 |
| --- | --- |
| Windows 10/11 x64 | 运行 `windows-x64-setup.exe`。使用便携版时，请完整解压 ZIP，并保留 `gtd.exe` 旁的 `runtime` 文件夹。客户端使用 Microsoft Edge WebView2，系统缺少时可由安装程序下载。 |
| macOS 13.5+（Apple Silicon） | 打开 `macos-arm64.dmg`，将 GTD 拖入「应用程序」。也可以解压应用 ZIP，直接获得 `GTD.app`。 |

下载后请对照 `SHA256SUMS.txt` 校验文件。Windows PowerShell 使用 `Get-FileHash -Algorithm SHA256 <文件>`，macOS 终端使用 `shasum -a 256 <文件>`。

- Windows 安装包未签名。如果 SmartScreen 拦截，核对来源和校验值后，可在系统允许时选择「更多信息 → 仍要运行」。
- macOS 应用使用 ad-hoc 签名。如果首次打开时被拦截，核对来源和校验值后，可在「系统设置 → 隐私与安全性」中选择「仍要打开」。

桌面端默认保存到 `Downloads/GTD`。在「设置」中可更改目录、主题和语言，也可按平台导入 Netscape 格式的 Cookies。设置、Cookies 副本、任务历史、日志和本地视频的临时引用位于 Windows 的 `%LOCALAPPDATA%\com.markyang44.gtd` 或 macOS 的 `~/Library/Application Support/com.markyang44.gtd`。便携版同样使用当前用户的应用数据目录。Web 和 CLI 可继续从源码启动并使用各自原有的目录。

桌面端在解析链接、重试或重新下载前，按平台检查登录状态。先在本地检查有效期，再通过 HTTPS 向对应平台发送相关登录 Cookie 确认会话，每批每个平台只查一次。未登录或暂时无法确认时，可以取消，也可以继续尝试下载公开内容。在「设置」或下载前提示框内导入的新文件都要通过验证才会保存。遇到网络超时或平台限流，GTD 会保留原文件。没有文件时选择继续，本次启动期间同平台的新链接不再提示缺失。登录有效也不代表有权访问每条视频。

### 本地媒体工具

通过 **从文件 → 媒体工具** 或素材库中视频的更多菜单进入。桌面端直接读取选中的文件，不上传、不复制整段视频。原文件保持不变。

- **视频**　拖动时间轴预览，设定起止点。选比例后拖动裁切框或用方向键微调，也可填入精确像素。选择压缩档和最大高度，保留一条或全部音轨，或导出静音 MP4。预估大小仅供参考，低码率视频转码后可能变大。
- **音轨**　按语言、标题和声道勾选音轨，逐条保存原始音轨或 MP3 V0。只要默认音轨时，可直接点「提取音频」。每个文件单独显示进度，支持取消和重试。若原文件变更、移动或引用过期，请重新选择。
- **命令行**　先用 `--info` 查看从 1 开始的音轨编号。以下示例分别导出带全部音轨的方形片段和第 1、3 条音轨。桌面与 CLI 可直接处理超过 2 GiB 的文件。

```bash
python main.py --local movie.mp4 --info
python main.py --local movie.mp4 --video --clip 5 00:26 --crop 1:1 --height 720 --quality balanced --tracks all
python main.py --local movie.mp4 --tracks 1,3 --audio-format mp3 --output-dir exports
```

### 订阅、后台运行与素材库

1. 在「订阅 → 添加订阅」粘贴 YouTube 频道、Shorts 栏目、播放列表或 Bilibili 空间、合集链接。选择预设、目录和检查频率。首次成功检查只记录已有内容，之后默认由你勾选新增条目。可以暂停、立即检查、编辑或取消订阅。
2. **自动下载** 仅处理开启后的新增条目。GTD 会跳过队列和历史中相同规格的任务。一次新增超过 20 项，或频道列表完全改变、无法判断先后时，留给你确认。已有待选项不会自动下载。每个订阅保存一份独立的预设和路径。
3. **设置 → 关闭窗口后继续运行** 让下载和订阅检查留在后台。可选系统通知，只显示数量。在 macOS 菜单栏或 Windows 系统托盘中打开或退出 GTD。完全退出后停止检查，下次启动再检查到期订阅。
4. **素材库** 可搜索文件、作者和目录，按来源、类型、收藏或可用状态筛选，按时间、大小或名称排序。点文件名查看路径，点文件夹图标定位文件。移除记录会保留本地文件及下载历史。仅索引 GTD 的成功输出，首次升级会导入保留的历史。

最多 50 个订阅，检查间隔可选 15 分钟、1 小时、6 小时或 1 天。频道检查最近 50 条投稿，合集上限 500 项。停用太久可能错过较早的更新。订阅会使用本机已导入的对应平台 Cookie，登录或限流问题可在订阅页查看。Instagram 继续支持按链接下载。

### 队列恢复、片段下载与独立字幕

- **队列恢复**　单个或批量暂停排队中、标准下载中的任务。在排队或已暂停分组内拖动排序，也可以聚焦任务后按 Alt / Option + ↑ 或 ↓。重启后到「队列」点「恢复」或「全部恢复」。GTD 使用原目录和原参数重新下载所选条目，保留已完成的文件。正在执行的 aria2c 极速任务不能暂停。
- **截取片段**　打开「画质与片段」或「片段与预设」，勾选「截取片段」。可输入秒数、`分:秒` 或 `时:分:秒`，最多三位小数。读取链接后也可选择源站章节。时间范围应用到本次所选各项，提交成功后清除，也可主动存入预设。暂不支持直播。直接复制媒体流时切点可能略有偏差，部分源站可能需要传输额外数据。
- **独立字幕**　选「字幕」，打开 SRT 选项，点「读取字幕」。选一种语言，或再选第二语言合并为一个 UTF-8 双语 SRT。只获取源站提供的字幕轨，自动字幕有标记，无需下载视频。可同时截取片段，字幕时间从片段起点重新计算。可选语言取决于源站及当前账号。

### 画质预览、下载预设与命名模板

直接粘贴链接并回车，默认仍下载最佳画质。桌面端点击输入框下方的 **画质与片段**（音频模式为 **片段与预设**），选择 **读取画质与章节** 可以先看可用格式。多条链接可切换查看，展开 **可用格式** 可以点选常用分辨率与编码。点击 **应用** 后回到输入框，确认后再下载。

- 画质上限按视频短边计算，横竖屏一致。可选 144p 到 4320p，涵盖 720p、1080p 和 4K。在上限内优先匹配 H.264、HEVC、VP9 或 AV1 源流。缺少优先编码时可改用其他编码，不放大、不转码。已知没有合适画质时会在下载前提示。
- 预计大小只计算音视频流，封面、字幕、封装和源站变化会影响最终大小。部分合集要到实际下载时才能确定格式。
- **存为预设…** 可在本机保留最多 24 组格式、字幕、弹幕、速度、目录和命名规则。选择预设后可点 **编辑…** 更新、改名或移除。预设可跟随默认目录，也能指定单独的目录，不会更改全局设置。网页版预设单独保存在当前浏览器。
- **自动归档** 可按作者、合集或频道、平台在保存目录下建立一层文件夹。没有合集信息时按作者归档。桌面和 Web 可将此选项存入预设。小文件以 B 或 KiB 显示。
- 命名模板留空沿用原有规则。可试用 `{index} {uploader} - {title} [{quality}]`。支持标题 `{title}`、作者 `{uploader}`、编号 `{id}`、平台 `{platform}`、发布日期 `{date}`、序号 `{index}`、规格 `{quality}` 和编码 `{codec}`。限 120 字符，不填路径。GTD 自动加扩展名、清理非法字符，同名时自动编号保留原文件。实际文件名以下载时的完整元数据为准。

### 批量预览与故障排查

- 桌面和 Web 端每次可输入 20 行。解析失败会标出原始输入序号和原因。提交可用项目后，未解析的链接留在输入框，便于单独重试。预览最多显示 1,000 项，每批最多选 100 项。
- GTD 按来源和输出选项检查本批、队列及保留的历史记录。已在排队或下载的相同任务不可重复添加。本批重复项和仍有文件的历史项默认不选，需要副本时可手动勾选。未找到文件时默认勾选补下。更换保存目录不会关闭提醒。不同分 P、轮播位置、音频格式和字幕选项会分别处理。
- 在「设置 → 关于」运行「故障诊断」，或展开失败任务检查对应目录。诊断会测试组件、可用空间和目录写入权限。复制前可查看完整报告，不含 Cookie、标题、网址和本地路径。诊断不会上传数据。
- 「检查更新」仅在点击时访问 GitHub，分别查询 GTD 和 yt-dlp 稳定版。通过 GTD 发布页获取安装包，核对校验值后退出并覆盖安装。下载核心随桌面版更新。
- CLI 跳过同批重复项，部分输入解析失败时继续处理其他链接，结束时列出失败序号并返回非零退出码。

[开发构建与发布说明](desktop/README.md) · [第三方依赖与许可证](desktop/scripts/third-party.md)

## 界面与实际使用

**下载工作区 · 深色主题**

视频和音频独立输入，可选择输出格式、字幕及自定义下载目录。

![GTD 中文下载工作区，深色主题](docs/screenshots/download-workspace.zh-CN.jpg)

<details>
<summary><strong>本地视频 → MP3 · 浅色主题</strong></summary>

上传视频，选择 MP3 V0，完成后直接从任务列表下载音频。

![GTD 中文本地音频提取界面，展示已完成的 MP3 任务，浅色主题](docs/screenshots/audio-extraction.zh-CN.jpg)

</details>

截图来自当前网页界面的独立本地会话。提取示例使用生成的测试视频，并实际执行 FFmpeg 转换；不包含个人媒体或账号数据。

## 功能概览

| 模块 | 能力 |
| --- | --- |
| 多平台下载 | 混合提交 YouTube、Instagram、Bilibili 链接或分享文案，自动识别平台；支持播放列表、合集和分 P 预览与选择 |
| 视频与音频 | 下载最高可用质量的视频与音轨；视频默认输出 MP4，音频可选 MP3 V0、源 FLAC、原始音频或 WAV PCM；支持封面写入与缺失封面兜底 |
| 字幕与弹幕 | 可选下载人工字幕、自动字幕及 Bilibili 弹幕，封装为可切换的 MKV 轨道 |
| 任务管理 | 显示进度、速度、预计剩余时间与结构化错误；支持取消、重试、重新下载和持久化历史 |
| 本地媒体工具 | 上传或拖放视频，裁剪、压缩导出 MP4 或分别保存多条音轨 |
| 界面与输出 | 中英文、深浅主题跨页面保存；支持自定义输出路径和 macOS / Windows 原生文件夹选择器 |

所有 Web 批次共用最多 **3 个工作槽**，本地导出也使用该队列；Bilibili 最多同时下载 **2 项**，Instagram 最多 **1 项**。CLI 每批采用相同并发上限。每批最多选择 100 项，合集预览最多列出前 1000 项并提示截断。

## 快速开始

### 1. 准备环境

| 依赖 | 用途 |
| --- | --- |
| Python 3.11+ 与 pip | 运行 Web 和 CLI，使用新版 YouTube 解析器。Python 3.10 仍可使用旧版解析器。 |
| FFmpeg 与 ffprobe | 音视频合并、媒体检查、音频转换与提取 |
| aria2c（可选） | Bilibili 极速模式；未安装时仍可使用标准下载 |
| Node.js 22（开发检查） | 运行 JavaScript 回归脚本 |

macOS 可通过已安装的 Homebrew 准备媒体工具：

```bash
brew install ffmpeg
# 可选
brew install aria2
```

Windows 请从 [Python 官网](https://www.python.org/downloads/windows/) 安装 Python，并按 [FFmpeg 下载页](https://ffmpeg.org/download.html) 的 Windows 链接安装包含 `ffmpeg.exe` 和 `ffprobe.exe` 的发行版，将其 `bin` 目录加入 `PATH`。安装后重新打开终端，确认以下命令可用：

```bash
ffmpeg -version
ffprobe -version
```

### 2. 获取源码并安装依赖

```bash
git clone https://github.com/MarkYang44/GTD.git
cd GTD
```

macOS：

```bash
python3 -m venv venv
source venv/bin/activate
python -m pip install -r requirements.txt
```

Windows PowerShell：

```powershell
py -3 -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
```

Windows 无须修改 PowerShell 执行策略或激活虚拟环境。下文命令中的 `python`，在未激活环境时替换为 `.\venv\Scripts\python.exe`；macOS 对应 `venv/bin/python`。

直接依赖以 [requirements.txt](requirements.txt) 为准，间接依赖由 pip 按系统与 Python 版本解析。请安装完整依赖文件，以包含封面处理等依赖。

### 3. 启动网页

```bash
python app.py
```

打开 **[http://127.0.0.1:8233](http://127.0.0.1:8233)**，在视频或音频区逐行粘贴链接。合集会先显示选择面板，提交后即可查看进度。默认输出到项目内 `downloads/`，也可在网页中选择其他目录。终端按 `Ctrl+C` 停止服务。

> 服务默认监听 `0.0.0.0:8233`，没有登录验证。同一局域网内能够连接该端口的设备可提交任务并访问结果；仅在可信网络使用，不要将端口映射到公网。远程访问时，文件夹选择器操作的是运行服务的电脑。

## 命令行使用

运行交互模式，按提示选择视频 / 音频、输出目录和待下载链接：

```bash
python main.py
```

也可以直接传入参数；以下示例中的链接需替换为实际目标：

```bash
# 下载视频；可在同一条命令后追加多个链接
python main.py "https://www.youtube.com/watch?v=VIDEO_ID"

# 只列出格式，然后按画质上限、优先编码和命名规则下载
python main.py --list-formats "https://www.youtube.com/watch?v=VIDEO_ID"
python main.py --quality 1080p --codec h264 --organize author --name-template "{index} {title} [{quality}]" "https://www.youtube.com/watch?v=VIDEO_ID"

# 截取一段视频，或单独保存双语字幕。--list-formats 也会列出章节和语言。
python main.py --clip 00:05.2 00:12.5 "https://www.youtube.com/watch?v=VIDEO_ID"
python main.py --subtitle-only --language en --secondary-language zh-hans "https://www.youtube.com/watch?v=VIDEO_ID"

# 选择音频输出：mp3 / flac / source / wav
python main.py --audio --audio-format mp3 "https://www.youtube.com/watch?v=VIDEO_ID"

# 播放列表或多分 P 必须明确选择条目
python main.py --items 1-5 "https://www.youtube.com/playlist?list=PLAYLIST_ID"

# 视频字幕、自动字幕与 Bilibili 弹幕
python main.py --subtitles --auto-subtitles --danmaku "https://www.bilibili.com/video/BV_ID"

# Bilibili 可选极速模式，需要 aria2c
python main.py --turbo "https://www.bilibili.com/video/BV_ID"
```

使用 `--output-dir "路径"` 指定目录，`--download-dir` 为等价别名。相对路径以项目根目录为基准，缺失目录会尝试创建；含空格的路径和所有 URL 均应加引号。合集可用 `--items all`，但仍受每批 100 项上限约束。参数模式会直接开始下载。

CLI 全部成功返回 `0`，存在失败或无有效链接返回 `1`，交互输入被用户中断返回 `130`。

## 输出与可用性

- **视频**：默认 MP4；开启字幕或弹幕后使用 MKV，字幕与 ASS 弹幕作为独立轨道。仅获取源站实际提供且当前账号可访问的内容；无法提取烧录在画面中的字幕。
- **音频**：MP3 使用 V0；`source` 保留选中源音轨的编码；`wav` 解码为 PCM。`flac` 仅在源站实际提供 FLAC 时使用，否则回退 MP3 V0；转码不会提升有损源的音质。
- **网页媒体工具** 的单文件上传上限为 2 GiB。支持的容器、暂存配额与清理规则见[网页指南](docs/WEB_GUIDE.md#本地媒体工具)。
- **文件保留**：重复下载采用 `(2)`、`(3)` 等后缀保留旧文件。服务重启后，未完成任务等待手动恢复。意外中断的尝试保留 `INTERRUPTED` 记录。
- **平台限制**：内容可用性取决于源站、账号权限及 yt-dlp 支持情况。Bilibili 可自适应选择源站提供的备用 CDN；极速模式失败时可降级为标准模式，实际速度仍取决于网络与 CDN。

## 数据与隐私

| 位置 | 内容 |
| --- | --- |
| `downloads/` 或自选目录 | 下载媒体与本地导出结果 |
| `state/tasks.sqlite3` | 任务历史、源链接、输出路径与结果；可用 `GTD_HISTORY_PATH` 指定其他位置 |
| `state/audio_uploads/` | 网页上传视频的临时副本 |
| `logs/downloader.jsonl` | 脱敏事件日志，按 10 MiB 轮转，最多保留 5 个备份 |
| 浏览器本地存储 | 语言、主题、最近输出目录 |

需要登录的内容，可在项目根目录放置 Netscape 格式的 `youtube_cookies.txt`、`instagram_cookies.txt` 或 `bilibili_cookies.txt`；平台专用文件优先于通用 `cookies.txt`。导出步骤见[Cookie 配置](docs/WEB_GUIDE.md#登录内容与-cookie)。更换 Cookie 后重启服务。

Cookie 等同于登录凭证；不要上传或提交。任务历史和媒体也可能包含个人信息。提交 Issue 时只提供必要的脱敏日志片段。

GTD 下载、合集预览、字幕 / 弹幕与极速模式使用**直连**。仅在自身进程内清除代理环境变量并设置 `NO_PROXY=*`，不修改系统、VPN 或终端配置；仍需当前网络能够访问源站。

## 常见问题

| 问题 | 建议 |
| --- | --- |
| 网页无法访问 | 确认 `python app.py` 持续运行，检查终端错误和 8233 端口占用 |
| 未检测到 FFmpeg / ffprobe | 确认两者位于 `PATH`，重开终端后重新启动 GTD |
| 要求登录或 `HTTP 403` | 确认浏览器账号有权播放，再更新对应平台 Cookie |
| `HTTP 429` / Bilibili `HTTP 412` | 降低请求频率并稍后重试；不要连续反复提交 |
| CDN 断连 / `NETWORK_CONNECTION_RESET` | 自动备用线路仍失败时，检查直连网络并稍后手动重试 |
| 提取提示 `NO_AUDIO` / `INPUT_EXPIRED` | 确认视频包含音轨；暂存已过期时重新上传 |
| 上游页面变化导致解析失败 | 按下方说明选择更新通道，重启后再试 |

可选的上游更新通道会安装持续变化的 yt-dlp 主分支；使用前应了解其可能与固定基线行为不同：

```bash
python -m pip install --upgrade --force-reinstall --no-cache-dir -r requirements-update.txt
# 恢复固定直接依赖基线
python -m pip install --force-reinstall -r requirements.txt
```

## 开发与验证

项目采用 Python + Flask / Jinja 与原生 HTML / CSS / JavaScript，无需前端构建步骤。Web 与 CLI 共用下载核心。

模块边界、应用工厂生命周期与兼容性约定见[架构与安全重构指南](docs/ARCHITECTURE.zh-CN.md)。

| 入口 / 目录 | 职责 |
| --- | --- |
| `app.py` / `main.py` | Web / CLI 入口 |
| `downloader.py` / `task_control.py` | 下载核心与任务调度 |
| `download_requests.py` / `web_runtime.py` | 请求校验与应用独立的资源生命周期 |
| `download_options.py` / `bilibili_recovery.py` | 下载配置与 CDN 恢复策略 |
| `local_media.py` / `local_audio.py` / `local_cli.py` / `audio_extract_routes.py` | 导出参数、媒体处理、命令行和网页接口 |
| `templates/` / `static/` | 网页模板、样式、脚本与资源 |
| `tests/` / `.github/workflows/tests.yml` | Python、JavaScript 与浏览器回归 |

在项目根目录运行；JavaScript 回归需 Node.js 22，真实音频测试需 FFmpeg / ffprobe：

```bash
python -m unittest discover -s tests -p "test_*.py"

# 可选：完整浏览器回归
python -m pip install -r requirements-dev.txt
python -m playwright install chromium
python -m unittest discover -s tests/browser -p "test_*.py"
```

CI 配置覆盖 macOS / Windows、Python 3.10 / 3.13。平台下载测试使用模拟响应，不代表实时源站连通性或下载速度；部分媒体测试在缺少 FFmpeg / ffprobe 时跳过。浏览器测试使用独立测试服务和临时状态目录。

## 使用边界与致谢

仅下载你拥有、获授权使用或平台允许下载的内容，遵守源站条款与适用法规。GTD 不绕过 DRM、登录权限或会员限制。

感谢 [yt-dlp](https://github.com/yt-dlp/yt-dlp)、[Flask](https://github.com/pallets/flask)、[FFmpeg](https://ffmpeg.org/)、[Mutagen](https://github.com/quodlibet/mutagen) 与 [aria2](https://github.com/aria2/aria2)。

<p align="center">Designed by Mark Yang</p>
