# GTD 使用参考

[返回项目首页](../README.zh-CN.md)

**中文** | [English](REFERENCE.en.md)

**Generalized Transmedia Downloader**

GTD stands for Generalized Transmedia Downloader.

A multi-platform media downloader designed for downloading and processing media from multiple online platforms.

YouTube + Instagram + Bilibili 视频与多格式音频批量下载工具，支持本地视频压缩、裁剪和多音轨提取。

这是一个基于 [yt-dlp](https://github.com/yt-dlp/yt-dlp) 的程序，可通过[桌面客户端](../README.zh-CN.md#桌面客户端)、**命令行**和**网页**使用。它可以在同一批任务中自动识别 YouTube、Instagram 和 Bilibili 链接，预览播放列表、合集与分 P，既能下载视频，也能按用户选择输出 **MP3 V0 / 源 FLAC / 原始音频 / WAV PCM**。下载位置可手动输入或通过系统界面选择；不配置时仍保存到项目内的 `downloads/` 文件夹。

网页与桌面共用本地媒体编辑器，导出任务复用现有任务队列。

## 功能

- 一次输入多个 YouTube、Instagram 与 Bilibili 链接
- Web 所有批次共用最多 3 个工作槽（包括本地音频提取），CLI 每批最多同时处理 3 项；Instagram 在 Web 跨批次及 CLI 每批均最多同时下载 1 项，超过上限自动排队
- 三个平台的链接可以任意混合，程序自动识别平台
- 提交前预览并选择播放列表、合集与分 P 条目；每批最多选择 100 项，单次预览最多汇总前 1000 项并明确提示截断
- YouTube 自动选择可用的最高画质与最高音质
- 音频模式选择源站可获取的最高质量音轨，可输出 MP3 V0、真实源 FLAC、原始音频或 WAV PCM
- 链接下载的音频与 MP4 视频优先嵌入源封面；源站无封面时随机使用内置兜底图
- Instagram 支持 Reels、视频帖子、IGTV 和有效期内的 Stories
- Bilibili 支持 `BV`、`av`、移动端视频、分 P 链接和 `b23.tv` 短链接
- Bilibili 大于 50 MiB 的文件可在源站返回的最多 4 个 CDN 主机间自适应测速；aria2c 极速模式为可选功能
- 使用 FFmpeg 合并音视频并输出 MP4，或处理 MP3 / FLAC / WAV 音频
- **命令行模式**：交互式输入和命令行参数两种运行方式
- **网页模式**：视频与音频使用两个独立输入区，支持合集选择、取消、重试与重新下载，并实时显示任务状态、下载速度和预计剩余时间
- **本地媒体工具** 支持预览、压缩、裁剪、静音与多音轨导出。
- **全站语言切换**：下载首页、使用说明、媒体工具共享中英文开关，浏览器记住选择并跨页面生效
- **深浅主题**：默认深色，可用全局滑块切换浅色；保留马石油绿点缀和花体标题，偏好跨页面保存
- **自定义下载位置**：CLI 与 Web 均可输入路径；Windows 使用预编译并缓存的 DPI-aware 现代资源管理器式文件夹窗口，macOS 使用系统文件夹选择器，留空保持使用 `downloads/`
- 单个链接下载失败时继续处理后续任务
- 错误使用稳定错误码和可执行建议；脱敏 JSONL 日志自动轮转
- 支持通用或平台专用 Cookie 文件
- 下载完成后显示成功、失败及文件路径汇总

### 字幕与 Bilibili 弹幕

视频区提供 **下载字幕**、**包含自动字幕** 和独立的 **Bilibili 弹幕** 开关，默认全部关闭。自动字幕需先开启下载字幕。开启任一功能时输出 **MKV**；字幕与弹幕作为独立可关闭轨道写入，可在 **IINA → 字幕** 原生菜单中选择（每次一条）。关闭所有选项时保持原有 MP4 输出；音频下载不使用这些选项。

只下载源站实际提供且当前登录权限可访问的字幕，不保证每个视频都有字幕；自动字幕可能有识别错误。弹幕仅适用于 Bilibili，并转换为 ASS 轨道。无法提取已经烧录在画面中的硬字幕。完成结果会显示轨道状态和获取失败提示，视频下载成功不代表字幕一定可用。 人工字幕最多 24 条，自动字幕优先原语言及中英文、最多 8 条；弹幕最多处理 20,000 条普通滚动、逆向、顶部或底部文字，高级脚本弹幕不支持。MKV 封装失败时保留原视频并提示，不会将失败伪报为内嵌成功。

命令行仅视频模式可用：`--subtitles` 下载字幕，`--auto-subtitles` 同时请求自动字幕（隐含 `--subtitles`），`--danmaku` 请求 Bilibili 弹幕。例如：

```bash
python main.py --subtitles --auto-subtitles --danmaku "https://www.bilibili.com/video/BV1xRuu6fEeA"
```

## 目录结构

主要文件与目录（省略部分内部辅助模块）：

```text
GTD/
├── main.py                      # 命令行入口
├── app.py                       # Web 服务入口
├── downloader.py                # 通用下载核心逻辑（main.py 与 app.py 共用）
├── media_cover.py               # 最终媒体封面检测与随机兜底写入
├── bilibili_acceleration.py     # Bilibili CDN 测速、缓存与极速模式策略
├── collection_resolver.py       # 播放列表、合集与分 P 预览/选择
├── task_control.py              # Web 共享队列、取消、重试与重新下载
├── task_history.py              # SQLite 任务历史
├── audio_output.py              # 音频格式和后处理配置
├── local_media.py               # 媒体信息、时间范围、裁切和音轨校验
├── local_audio.py               # 引用、暂存、FFprobe 检查与 FFmpeg 导出
├── local_cli.py                 # 本地媒体命令行入口
├── audio_extract_routes.py      # 本地视频上传、提取历史与结果下载 API
├── download_errors.py           # 结构化错误码与用户建议
├── download_logging.py          # 脱敏 JSONL 轮转日志
├── folder_picker.py             # Windows / macOS 原生文件夹选择器
├── guide_renderer.py            # 项目内网页说明 Markdown 安全渲染器
├── assets/fallback_covers/      # 6 张内置封面兜底图片
├── docs/
│   ├── WEB_GUIDE.md             # 中文网页使用说明
│   └── WEB_GUIDE.en.md          # 英文网页使用说明
├── templates/
│   ├── index.html               # Web 主界面
│   ├── guide.html               # Web 使用说明页面
│   ├── extract_audio.html       # 本地媒体工具页面
├── static/css/                  # 共用样式、主题和页面样式
├── static/js/                   # 语言、主题、动画及页面交互
├── tests/                       # 单元、JS 与浏览器回归测试
├── requirements.txt             # 固定直接依赖基线
├── requirements-dev.txt         # 浏览器测试依赖
├── requirements-update.txt      # 可选 yt-dlp 上游更新通道
├── README.md                    # 英文主文档
├── README.zh-CN.md              # 完整中文文档
├── README.en.md                 # 旧英文链接兼容入口
├── cookies.txt                  # 可选：通用 Cookie
├── youtube_cookies.txt          # 可选：YouTube 专用 Cookie
├── instagram_cookies.txt        # 可选：Instagram 专用 Cookie
├── bilibili_cookies.txt         # 可选：Bilibili 专用 Cookie
├── downloads/                   # 默认下载与提取输出目录，自动创建
├── state/                       # tasks.sqlite3 任务历史及 audio_uploads 暂存
└── logs/                        # 首次记录任务事件时自动创建
```

Cookie 文件均为可选文件，不配置时无需创建。平台专用 Cookie 的优先级高于 `cookies.txt`。

## 一、准备运行环境

需要安装：

- Python 3.10 或更高版本
- pip
- FFmpeg 和 ffprobe（通常随 FFmpeg 一同安装）

先将本项目下载或克隆到本机，然后在终端中进入项目根目录：

```bash
git clone https://github.com/MarkYang44/GTD.git
cd GTD
```

如果项目已经位于本机，下面的路径只是示例，请替换为项目在你电脑上的实际位置。

macOS（Terminal）：

```bash
cd /path/to/GTD
```

Windows（PowerShell）：

```powershell
cd "C:\path\to\GTD"
```

> 路径中包含空格时，macOS 和 Windows 都应使用引号包住完整路径。

确认 Python 版本：

macOS：

```bash
python3 --version
python3 -m pip --version
```

Windows（PowerShell）：

```powershell
python --version
python -m pip --version
```

创建并启用虚拟环境：

macOS：

```bash
python3 -m venv venv
source venv/bin/activate
```

Windows PowerShell：

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
```

如果 Windows PowerShell 的执行策略不允许运行激活脚本，可以不激活虚拟环境，直接使用其中的 Python：

```powershell
.\venv\Scripts\python.exe -m pip --version
```

安装 Python 依赖：

macOS（已激活虚拟环境）：

```bash
python -m pip install -r requirements.txt
```

Windows PowerShell（无需激活虚拟环境）：

```powershell
.\venv\Scripts\python.exe -m pip install -r requirements.txt
```

`requirements.txt` 会同时安装 yt-dlp 和 `mutagen`；后者用于检测并写入 MP3、FLAC、M4A/MP4、OGG 与 Opus 的封面元数据。请通过依赖文件安装，不要只单独安装 yt-dlp。

默认依赖固定为 yt-dlp `2026.7.4`、Flask `3.1.3` 和 Mutagen `1.48.1`。这是直接依赖的版本基线；间接依赖仍由 pip 按 Python 版本与操作系统解析，不是完整的跨平台锁文件。Python 低于 3.10 时，Web 和命令行入口会提示升级；升级后请重新创建虚拟环境。

如果平台改版导致解析失败，可主动安装 yt-dlp 的上游开发版本：

```bash
python -m pip install --upgrade --force-reinstall --no-cache-dir -r requirements-update.txt
```

该通道会随上游变化，可能与基线行为不同。恢复基线可运行 `python -m pip install --force-reinstall -r requirements.txt`。更新或恢复后需重启 Web 服务。

后续示例默认虚拟环境已经启用，因此统一使用 `python`。如果 Windows PowerShell 未启用虚拟环境，请将示例开头的 `python` 替换为 `.\venv\Scripts\python.exe`，例如使用 `.\venv\Scripts\python.exe app.py` 启动网站。

## 二、安装 FFmpeg

FFmpeg 用于合并最高质量的视频流和音频流、封装 MP4，以及处理 MP3、FLAC、原始音轨封装、WAV 和封面。没有 FFmpeg 时部分音视频输出无法完成；本地视频提取页同时需要 ffprobe 识别音轨。

macOS：

```bash
brew install ffmpeg
ffmpeg -version
```

Ubuntu / Debian：

```bash
sudo apt update
sudo apt install ffmpeg
ffmpeg -version
```

Windows：

1. 从 [FFmpeg 下载页](https://ffmpeg.org/download.html)下载 Windows 版本。
2. 解压后将 `bin` 目录加入系统 `PATH`。
3. 重新打开 PowerShell 并运行 `ffmpeg -version` 验证安装。

无论使用哪个系统，都应确认 `ffmpeg -version` 和 `ffprobe -version` 能在启动服务的同一终端正常运行；本地视频提取缺少任一程序都会返回 `FFMPEG_MISSING`。

### 可选：安装 aria2c 极速模式

标准模式不需要 aria2c。macOS 用户如需启用 Bilibili“极速模式”，可安装：

```bash
brew install aria2
aria2c --version
```

Windows PowerShell 可将官方 Windows 版本安装到项目本地目录，无需修改系统 `PATH`：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\install_aria2_windows.ps1
```

项目会依次检测 `MVD_ARIA2C_PATH`、`ARIA2C_PATH`、项目本地
`tools\aria2\aria2c.exe`、系统 `PATH`、WinGet Links、WinGet 实际包目录和
Scoop shims。Web 服务安装后需要重启，页面才会重新读取能力状态。

未安装或 aria2c 运行失败时，程序会自动切换回标准模式；YouTube 和 Instagram 不使用该加速器。

---

## 三、命令行模式

### 自动归档

通过 `--organize author`、`--organize collection` 或 `--organize platform` 按作者、合集或平台在输出目录下创建一层子目录。没有合集信息时使用作者。此选项与命名模板独立，同名文件自动加序号。省略参数时仍直接存入输出目录。

```bash
python main.py --organize author --name-template "{title} [{id}]" "https://www.youtube.com/watch?v=VIDEO_ID"
```

用 `--list-formats URL` 查看可用章节、起止秒数和字幕语言。按需组合以下选项。

- `--clip 00:10.5 01:20` 或 `--start 10.5 --end 80` 截取视频、音频或字幕。省略开始时间时从零开始。仅支持点播，切点可能有少许偏差。
- `--subtitle-only` 独立导出 SRT，可附加 `--language en --secondary-language zh-hans` 合并两种源站语言。仅需一种语言时省略第二语言。与视频内嵌字幕参数分开使用。

### 方式 A：交互式批量输入

在项目目录并启用虚拟环境后运行（macOS 和 Windows 通用）：

```bash
python main.py
```

程序会先要求选择下载类型：直接回车或输入 `1` 下载视频，输入 `2` 下载音频。选择音频后，可继续选择 MP3 V0、源 FLAC、原始音频或 WAV PCM；随后可保留默认 `downloads/`、手动输入路径，或在 Windows/macOS 上打开系统文件夹选择器。最后逐行请求链接，YouTube、Instagram 与 Bilibili 链接可以交替输入。

可以直接粘贴平台生成的分享文案，每行仍表示一个任务。程序会自动忽略标题并提取其中的第一个 HTTP(S) 链接，例如：

```text
【【梗百科】不X你们X什么是啥梗？！】https://www.bilibili.com/video/BV1xRuu6fEeA?vd_source=c29bf1bb20fc12664dae270045332759
```

```text
链接 1（空行结束）: https://www.youtube.com/watch?v=xxxx
链接 2（空行结束）: https://www.instagram.com/reel/yyyy/
链接 3（空行结束）: https://www.bilibili.com/video/BV1GJ411x7h7
链接 4（空行结束）:
```

输入最后一个链接后，再按一次回车提交空行。若检测到播放列表、合集或分 P，程序会先显示有序条目；输入 `all`、`1,3-5` 等选择（最多 100 项），再检查任务并在 `开始下载？(Y/n):` 后直接按回车或输入 `y`。

### 方式 B：通过命令行一次传入多个链接

下载视频（默认行为）：

macOS：

```bash
python main.py \
  "https://www.youtube.com/watch?v=xxxx" \
  "https://www.instagram.com/reel/yyyy/" \
  "https://www.bilibili.com/video/BV1GJ411x7h7?p=2"
```

Windows PowerShell：

```powershell
python main.py `
  "https://www.youtube.com/watch?v=xxxx" `
  "https://www.instagram.com/reel/yyyy/" `
  "https://www.bilibili.com/video/BV1GJ411x7h7?p=2"
```

只下载最高可用音质并转换为 MP3：

macOS：

```bash
python main.py --audio \
  "https://www.youtube.com/watch?v=xxxx" \
  "https://www.instagram.com/reel/yyyy/" \
  "https://b23.tv/BV1GJ411x7h7"
```

Windows PowerShell：

```powershell
python main.py --audio `
  "https://www.youtube.com/watch?v=xxxx" `
  "https://www.instagram.com/reel/yyyy/" `
  "https://b23.tv/BV1GJ411x7h7"
```

请求保留源 FLAC（仅在源站确实提供 FLAC 时输出无损文件）：

```bash
python main.py --audio --flac "https://www.bilibili.com/video/BV1fsTM6CE9P"
```

如果该内容没有 FLAC 音轨，任务不会失败，而是显示“源站未提供 FLAC，已自动回退至 MP3 V0”并输出 MP3 V0。

使用统一的 `--audio-format` 参数选择四种音频输出：

```bash
python main.py --audio --audio-format mp3 "https://youtu.be/xxxx"
python main.py --audio --audio-format flac "https://www.bilibili.com/video/BV1fsTM6CE9P"
python main.py --audio --audio-format source "https://youtu.be/xxxx"
python main.py --audio --audio-format wav "https://youtu.be/xxxx"
```

`source` 保留 yt-dlp 选中源音轨的实际编码与扩展名；`wav` 解码为未压缩 PCM，文件通常明显更大，但不会让有损源恢复为无损音质。旧命令 `--audio --flac` 仍然兼容，等价于 `--audio --audio-format flac`。

通过参数指定下载位置（路径不存在时会自动创建）：

macOS：

```bash
python main.py --output-dir "$HOME/Movies/GTD" "https://youtu.be/xxxx"
```

Windows PowerShell：

```powershell
python main.py --output-dir "D:\Media\GTD" "https://youtu.be/xxxx"
```

`--download-dir` 是 `--output-dir` 的等价别名。相对路径以项目根目录为基准；路径必须可创建且可写。省略参数或传入空值时，默认位置保持为项目内的 `downloads/`。

下载播放列表、合集或 Bilibili 分 P 时，命令行参数模式必须明确指定条目：

```bash
# 下载前 5 项
python main.py --items 1-5 "https://www.youtube.com/playlist?list=xxxx"

# 下载全部可用项；超过 100 项时会拒绝并要求缩小范围
python main.py --audio --audio-format source --items all \
  "https://www.bilibili.com/video/BVxxxxxxxxxx"
```

为 Bilibili 视频启用可选极速模式：

```bash
python main.py --turbo "https://www.bilibili.com/video/BV1xRuu6fEeA"
```

为 Bilibili MP3 音频启用可选极速模式：

```bash
python main.py --audio --turbo "https://www.bilibili.com/video/BV1xRuu6fEeA"
```

命令行参数模式不再二次确认，会立即开始下载。合集未带 `--items` 时会停止并给出中文提示，避免意外下载整个列表。`--flac` 与 `--audio-format` 只能和 `--audio` 一起使用；`--audio`、`--audio-format`、`--output-dir`、`--items` 与 `--turbo` 建议放在 URL 前面。未带 `--turbo` 时始终使用标准模式。始终用引号包住链接和包含空格的目录，避免特殊字符被终端解释。macOS 终端使用反斜杠 `\` 续行，Windows PowerShell 使用反引号 `` ` `` 续行；也可以将整条命令写在同一行。

### 查看下载结果

任务结束后，视频汇总会显示平台、标题、分辨率、文件大小和保存路径；音频汇总会显示实际输出格式、源编码/码率、是否发生 FLAC 回退、文件大小和保存路径。未自定义位置时，文件保存在项目根目录下的 `downloads/`：

```text
GTD/
└── downloads/
```

若其中一个链接失败，程序仍会继续下载剩余链接，并在最终汇总中列出失败项。

---

## 四、网页模式

除了命令行外，你也可以通过本地浏览器界面操作。

### 启动 Web 服务

在项目目录并启用虚拟环境后运行（macOS 和 Windows 通用）：

```bash
python app.py
```

启动后会显示：

```text
========================================================
  🎬 GTD — Generalized Transmedia Downloader — Web 模式
========================================================
  本机访问:    http://127.0.0.1:8233
  局域网访问:  http://<本机局域网 IP>:8233
  默认下载目录: /项目实际路径/GTD/downloads
  按 Ctrl+C 停止服务
========================================================
```

### 浏览器中访问

在运行服务的电脑上访问 **http://127.0.0.1:8233**。

同一局域网内的其他设备访问 **http://<本机局域网 IP>:8233**。可以在 Mac 终端执行 `ipconfig getifaddr en0` 查询 Wi-Fi 的局域网 IP；如果 macOS 防火墙询问是否允许 Python 接收入站连接，请选择允许。访客网络或启用了客户端隔离的 Wi-Fi 可能禁止设备之间互访。

> Web 服务未提供登录验证。局域网中能够连接服务电脑的设备都可以提交下载/提取任务并访问任务结果；不要将 8233 端口映射到公网。

### 本地媒体工具

在首页点 **提取音频、压缩或裁剪**，或访问 `/extract-audio`。选择或拖入视频，网页会把文件上传到运行 GTD 的服务器，单个文件不超过 2 GiB。支持 MP4/MOV、MKV/WebM、AVI、MPEG-TS/MPEG、FLV、ASF 和 Ogg 等容器。

- **提取音频** 直接使用默认音轨。没有默认标记时使用第一条。可保留原始编码或转换成 MP3 V0。
- **编辑视频与音轨 → 视频** 拖动时间轴预览画面，设置起止点。可按比例裁切，拖动画框或用方向键微调，也可输入偶数像素的宽、高、X 和 Y。选择压缩档、最大高度以及保留的音轨，导出 MP4。预估大小会随设置变化，实际大小以文件为准。
- **编辑视频与音轨 → 提取音轨** 可一次勾选最多 100 条音轨，每条单独保存。原始音轨直接复制，部分剪切点可能略有偏差。AAC 通常保存为 M4A。多声道转 MP3 时混合为立体声。

上传和处理分别显示进度。任务支持取消和重试。导出结果保存在服务器的 `downloads` 目录，完成后可逐个下载。重复导出追加序号，源视频保持不变。编辑过程不保留章节、字幕或附件。

网页上传副本在 `state/audio_uploads` 暂存 24 小时，合计上限 8 GiB 或 256 个文件。服务启动、上传或刷新导出历史时清理过期且不在队列中的副本。过期后需重新上传才能重试，已完成的导出文件仍保留。

桌面版的「从文件」和素材库视频菜单都可打开媒体工具。桌面与 CLI 直接读取本地视频，无需上传。输入文件变更或失效时需要重新选择。先用 `--info` 查看音轨编号和尺寸。

```bash
python main.py --local movie.mp4 --info
python main.py --local movie.mp4 --video --clip 5 00:26 --crop 1:1 --height 720 --quality balanced --tracks all
python main.py --local movie.mp4 --tracks 1,3 --audio-format mp3 --output-dir exports
```

`--video` 导出 MP4，默认使用均衡档并限制为 1080p。可选 `--quality small|balanced|high`、`--height 0|480|720|1080|1440|2160`（0 保留裁切后的高度），以及 `--crop 16:9|9:16|1:1|4:3` 或 `宽:高:X:Y`（宽高至少为 16）。音视频都接受 `--clip` 的起止秒数或 `HH:MM:SS.mmm`。视频可用 `--tracks mute`、`all`、`default` 或单个编号。省略 `--video` 则分轨导出，可用逗号分隔编号和 `--audio-format source|mp3`。

### 切换网页语言

下载首页（`/`）、使用说明（`/guide`）与媒体工具（`/extract-audio`）共用中英文开关，浏览器保存偏好；切换时保留输入和任务状态。

右上角的 **深色 / 浅色** 滑块可切换主题：默认使用深色，浅色采用简约白色与浅灰背景，两种主题均保留马石油绿点缀。主题选择独立于语言设置，浏览器会记住并跨页面、标签页同步。

`README.md` 是英文主文档，`README.zh-CN.md` 是完整中文版本，顶部链接可相互切换。旧的 `README.en.md` 继续提供英文入口。

### 网页操作流程

1. 下载视频时，在 **“最高画质视频”** 区块粘贴链接或分享文案；只需要音频时，在独立的 **“最高音质音频”** 区块操作。
2. 音频可选 **MP3 V0**、**源 FLAC**、**原始音频**或 **WAV PCM**。原始音频的扩展名取决于源流；WAV 文件较大且不会提升源音质；源站没有 FLAC 时会自动回退 MP3 V0。
3. 在对应区块的 **“下载位置”** 中手动输入 Windows 或 macOS 文件夹路径，也可点击 **“选择文件夹”** 打开运行 Web 服务的这台电脑上的系统选择器；留空则继续使用页面提示的默认 `downloads/`。
4. 点击下载后，系统先读取输入。单条内容保持一键提交；播放列表、合集与分 P 会显示共享预览面板，可勾选条目、全选并查看计数，一次最多提交 100 项。
5. 视频卡片与音频卡片各有独立的 **“极速模式”** 开关。检测不到 aria2c 时，开关会禁用；该开关只用于 Bilibili。
6. 后端所有批次共用最多 3 个工作槽，其中 Bilibili 最多同时运行 2 项，Instagram 最多同时运行 1 项。超过上限的任务保持“等待中”，有空位后自动开始。
7. 下方任务列表会显示等待、下载、不可中断的极速下载、完成、失败和已取消状态，并显示下载速度、预计剩余时间、进度、输出规格及保存路径。
8. 失败任务显示稳定的 `error_code`，以及当前网页语言的说明和建议；每次尝试可展开查看状态和时间。
9. 可取消等待中或标准下载任务；失败/取消后可重试，也可一次重试任务区中所有可重试的失败项；完成后可重新下载并保留旧文件。
10. 每个输入区都有独立的 **“清空”** 按钮，提交成功后输入框也会自动清空。前一批仍在下载时也可继续提交；所有进行中的批次都会保留在任务列表中，最新的排在最上方，下载中与排队数统计全部批次。任务会保持本批次选择的下载位置，重试和重新下载不会退回默认目录。

> 下载位置的文件夹选择器只会在运行 Flask 的 Windows/macOS 电脑上弹出；其他设备访问时，选择的仍是服务端目录。系统选择器不可用时可手动输入服务端路径。视频提取页的文件选择框则用于上传当前浏览器设备上由用户明确选择的视频，两者用途不同。

### 暂停、恢复、取消与重试

标准任务可暂停，排队时可上移或下移。恢复会重新传输该条目。

- **取消**：等待任务立即取消；正在运行的标准任务在下载器的下一个协作检查点停止，并清理本次新生成的临时文件。
- **aria2c 极速任务**：进入“不可中断”状态后不提供取消按钮，必须等待该任务完成；这是已确认的极速模式行为。
- **重试**：失败或取消任务重新进入同一队列，并保留尝试记录（重启后恢复最近 20 次）。不可重试错误不会显示重试操作。
- **重新下载**：只针对已完成任务，生成新任务且不覆盖原文件；新文件使用 `(2)`、`(3)` 等递增后缀。
- **批次保留**：任务历史保存在本机 `state/tasks.sqlite3`（可用环境变量 `GTD_HISTORY_PATH` 指定路径），记录源链接（本地提取记录上传标识及文件名）、输出路径与任务结果，不存储 Cookie 文件或下载器内部对象。按 100 个批次的上限优先清理最早结束的批次，保留仍在运行和等待恢复的任务。刷新后会展示可恢复的批次，其他记录可在「任务历史」打开。刷新页面不会取消后台任务。服务重启后，中断的尝试会留下 `INTERRUPTED` 记录。点「恢复」后，GTD 按原设置重新下载该项，保留已完成文件。

### 测试批量下载

可以用以下公开测试链接验证网页功能：

```text
https://www.youtube.com/watch?v=jNQXAC9IVRw
https://www.youtube.com/watch?v=BaW_jenozKc
```

将上面两个链接粘贴到视频或音频区块（一行一个），点击对应下载按钮，观察任务状态从“等待中”→“下载中”→“下载完成”的变化过程。

### 停止 Web 服务

在终端中按 `Ctrl+C` 即可停止 Flask 服务。

---

## 五、支持的链接

| 平台 | 类型 | 示例 |
|---|---|---|
| YouTube | 标准视频 | `https://www.youtube.com/watch?v=xxxx` |
| YouTube | 短链接 | `https://youtu.be/xxxx` |
| YouTube | Shorts | `https://www.youtube.com/shorts/xxxx` |
| YouTube | 直播或回放 | `https://www.youtube.com/live/xxxx` |
| YouTube | 嵌入视频 | `https://www.youtube.com/embed/xxxx` |
| YouTube Music | 视频 | `https://music.youtube.com/watch?v=xxxx` |
| YouTube | 播放列表 | `https://www.youtube.com/playlist?list=xxxx` |
| YouTube | 带列表参数的视频 | `https://www.youtube.com/watch?v=xxxx&list=yyyy` |
| Instagram | Reels | `https://www.instagram.com/reel/xxxx/` |
| Instagram | 视频帖子 | `https://www.instagram.com/p/xxxx/` |
| Instagram | IGTV | `https://www.instagram.com/tv/xxxx/` |
| Instagram | Stories | `https://www.instagram.com/stories/username/xxxx/` |
| Bilibili | BV 视频 | `https://www.bilibili.com/video/BV1GJ411x7h7` |
| Bilibili | av 视频 | `https://www.bilibili.com/video/av170001` |
| Bilibili | 移动端视频 | `https://m.bilibili.com/video/BV1GJ411x7h7` |
| Bilibili | 指定分 P | `https://www.bilibili.com/video/BV1GJ411x7h7?p=2` |
| Bilibili | 多分 P 视频 | `https://www.bilibili.com/video/BVxxxxxxxxxx` |
| Bilibili | 合集 / 列表 | `https://www.bilibili.com/list/...`、`/medialist/...` |
| Bilibili | UP 主合集 | `https://space.bilibili.com/123/lists/...` |
| Bilibili | 短链接 | `https://b23.tv/BV1GJ411x7h7` |

程序会预览并选择 YouTube 播放列表、Bilibili 多分 P、`list` / `medialist` 及 UP 主 `lists` 页面；能否展开仍取决于 yt-dlp、页面公开状态和当前 Cookie 权限。Instagram 多视频帖子可按提取器返回结果预览，图片条目会标记为不可下载。

当前不承诺支持需要额外业务接口、DRM 或特殊账号权限的 Bilibili 番剧批量页、稍后再看、私密收藏夹，以及平台未向 yt-dlp 暴露条目的页面。无法解析时会返回 `COLLECTION_EXTRACT_FAILED`，不会静默下载错误内容。无论来源有多少条，一次最多选择 100 项；单次最多解析 20 行输入并汇总前 1000 个预览条目，发生截断时网页会明确提示，可拆分链接继续选择。

### 输出文件名与音质说明

以下规则用于平台链接下载；本地视频提取的命名与封装规则见上文对应章节。

- YouTube 视频和音频使用内容标题命名；Instagram 与 Bilibili 文件名继续附加内容 ID，基础形式分别如 `Video by author [ABC123].mp3`、`标题 [内容ID].mp4` 和 `标题 [内容ID].mp3`，避免同标题内容互相覆盖。
- 实际音频文件名会在扩展名前追加真实规格。例如，以约 1521 kbps 的源 FLAC 转换 MP3 时得到 `标题 [内容ID] [MP3 V0 · 源FLAC 1521kbps].mp3`；保留源文件时得到 `标题 [内容ID] [FLAC Lossless · 1521kbps].flac`。
- MP3 V0 会先选取源站可获取的最高质量音轨，再使用 FFmpeg 的最高 VBR 品质设置转换。即使输入是 Hi-Res FLAC，MP3 成品仍是有损音频，不能保留真正的无损数据。
- “源 FLAC”只在提取结果确实包含 FLAC 音轨时直接输出 FLAC；程序不会把 AAC、Opus 等有损源转码并伪装成 FLAC。没有 FLAC 时自动回退 MP3 V0。
- 源封面始终优先，绝不会被兜底图片替换。MP3、FLAC、M4A、OGG、Opus 和 MP4 会先尝试嵌入视频的源封面；最终文件仍无封面时，程序会随机选择一张内置兜底图并写入容器元数据，不会在下载目录生成额外的 JPG 文件。
- 随机选择按每次下载独立执行，因此每次重试或重新下载都可能选择不同图片。WAV 和 WebM 不支持封面写入，程序不会仅为封面而转码或重封装它们。
- 兜底资源缺失、媒体标签损坏或写入失败时只记录警告；封面处理失败不会让已完成的媒体下载变为失败，也不会删除或回滚已下载文件。

### Bilibili 下载加速策略

- 选中流的大小不超过 50 MiB，或无法确定大小时：不额外测速，沿用当前 10 MiB 原生 HTTP 分块。
- 选中流的大小大于 50 MiB 时：仅从 Bilibili 响应提供的 HTTPS CDN 主机中最多测试 4 个，每个主机读取 512 KiB 样本，再比较 4 MiB 与 10 MiB 分块的实际表现。
- 测速结果在内存中缓存 30 分钟；Web 服务或命令行进程重启后缓存清空。
- 程序不修改或猜测 CDN 域名，也不会绕过平台的权限、风控或限速机制。
- aria2c 不可用、执行失败，或选中的 CDN 返回 `HTTP 403` / `HTTP 412` 时，会自动切换回标准模式或原始 CDN 继续尝试。
- 实际速度仍取决于地区、网络路由、账号状态和 Bilibili 当前 CDN 负载，无法保证固定幅度的提升。

### 结构化错误码与日志

网页会显示稳定的错误码，以及当前语言的说明和建议，例如 `AUTH_REQUIRED`、`NETWORK_TIMEOUT`、`RATE_LIMITED`、`FORMAT_UNAVAILABLE`、`COLLECTION_EXTRACT_FAILED`、`ARIA2_FAILED` 与 `POSTPROCESS_FAILED`。CLI 下载错误使用相同格式并保留中文说明，便于区分凭证、网络、格式、合集解析和后处理问题。

任务事件写入 `logs/downloader.jsonl`，每行一个 JSON 对象。单个日志达到 10 MiB 后自动轮转，最多保留 5 个备份。日志仅记录任务阶段、平台、媒体/音频格式、速度模式、尝试次数、耗时与错误字段；URL 查询参数、Cookie、Authorization、Token 和密码会被脱敏。日志目录不可写时只显示一次警告，不会让下载任务失败。

排查问题时可以查看最近事件：

```bash
tail -n 50 logs/downloader.jsonl
```

不要将整个日志或 Cookie 文件公开上传；即使日志已自动脱敏，也应只分享解决问题所需的最小片段。

## 六、需要登录时配置 Cookie

公开内容通常可以直接下载。私密内容、年龄限制内容或平台要求登录的内容需要有效 Cookie，并且当前登录账号必须本来就有权访问该内容。本程序不会绕过访问权限。

### 安装可信的 Cookie 导出扩展

本项目推荐开源扩展 **Get cookies.txt LOCALLY**。请通过下面的官方页面安装，并核对扩展名称及 GitHub 仓库；不要安装名称相似的旧版 **Get cookies.txt** 或来源不明的同名扩展。

- Chrome / Edge：[Chrome Web Store 安装页面](https://chromewebstore.google.com/detail/get-cookiestxt-locally/cclelndahbckbenkjhflpdbgdldlbecc)
- Firefox：[Mozilla Add-ons 安装页面](https://addons.mozilla.org/en-US/firefox/addon/get-cookies-txt-locally/)
- 源代码与隐私说明：[kairi003/Get-cookies.txt-LOCALLY](https://github.com/kairi003/Get-cookies.txt-LOCALLY)

#### Chrome / Edge 安装

1. 打开上面的 Chrome Web Store 页面。
2. Chrome 点击 **“添加至 Chrome”**；Edge 点击 **“获取”**，若浏览器提示允许来自其他应用商店的扩展，请先确认页面域名确实是 `chromewebstore.google.com` 再允许。
3. 在浏览器扩展菜单中固定 **Get cookies.txt LOCALLY**，方便在目标平台页面使用。

#### Firefox 安装

1. 打开上面的 Mozilla Add-ons 页面。
2. 点击 **“添加到 Firefox”**，阅读权限说明后确认安装。
3. 在扩展管理器中允许该扩展访问目标平台页面；否则它无法读取并导出当前站点 Cookie。

### 按平台导出 Cookie

YouTube、Instagram 和 Bilibili 分别执行一次以下步骤，不要把三个站点的 Cookie 混在同一个平台专用文件中：

1. 在浏览器中登录目标平台，并打开该平台的视频页面，确认当前账号能够正常播放目标内容。
2. 保持目标平台页面为当前标签页，打开 **Get cookies.txt LOCALLY**。
3. 选择 **Netscape** 格式，使用扩展的当前站点导出功能，仅导出当前平台域名的 Cookie。
4. 保存文件后，用纯文本编辑器打开并检查首行包含 `# Netscape HTTP Cookie File`。不要修改后续 Cookie 行。
5. 将文件移动到本项目根目录，与 `main.py` 同级，并按平台重命名：

| 当前登录平台 | 建议打开的页面 | 保存文件名 |
|---|---|---|
| YouTube | `https://www.youtube.com/` | `youtube_cookies.txt` |
| Instagram | `https://www.instagram.com/` | `instagram_cookies.txt` |
| Bilibili | `https://www.bilibili.com/` | `bilibili_cookies.txt` |

平台专用 Cookie 优先于通用 `cookies.txt`。建议使用上表中的独立文件名；只有确实需要一个通用回退文件时才使用 `cookies.txt`。

### 让新 Cookie 生效

- CLI：结束当前命令后重新运行 `python main.py`。
- Web：停止正在运行的服务，重新执行 `python app.py`，即重启 8233 Web 服务，然后刷新页面并重新提交任务。
- 如果仍然提示登录、`HTTP 403` 或 Bilibili `HTTP 412`，先确认浏览器中的登录状态仍有效，再重新导出对应平台 Cookie。Cookie 过期或账号退出后必须重新导出。

### Cookie 安全

Cookie 文件等同于登录凭证。不要上传、分享、截图或提交到 Git，也不要粘贴到聊天、Issue 或日志中。扩展只应从上述官方商店链接安装。若 Cookie 已泄露，应立即在对应平台退出其他会话或撤销登录状态，必要时修改密码，然后删除旧文件并重新导出。

## 七、常见问题

| 问题 | 处理方式 |
|---|---|
| 未检测到 FFmpeg / ffprobe | 按上文安装 FFmpeg，并重新打开终端验证 `ffmpeg -version` 与 `ffprobe -version` |
| 本地视频提取提示 `NO_AUDIO` / `INVALID_MEDIA` | 检查容器和视频流。无音轨的视频可导出静音 MP4 |
| 提取任务提示 `INPUT_EXPIRED` | 上传副本已被清理或丢失，请重新上传；已完成输出不受暂存清理影响 |
| 上传提示 `UPLOAD_TOO_LARGE` / `UPLOAD_STORAGE_FULL` | 单文件上限 2 GiB；暂存上限 8 GiB / 256 文件，过期的非活动副本按前述时机清理 |
| `HTTP 403` 或要求登录 | 配置对应平台的 Cookie，确认浏览器中可正常打开链接 |
| `HTTP 429` | 请求过于频繁，暂停一段时间后再试 |
| Instagram Story 无法下载 | 确认 Story 尚未过期，且登录账号有访问权限 |
| Bilibili 画质受限、要求登录或会员 | 确认账号本来有权播放该内容，再导出完整 Cookie 保存为 `bilibili_cookies.txt` |
| Bilibili 风控或 `HTTP 412` | 降低请求频率，切换到可正常访问 Bilibili 的网络环境后稍后重试；登录内容同时配置 `bilibili_cookies.txt` |
| Bilibili 下载速度较慢 | 项目默认使用 10 MiB HTTP 分块，大文件可能自适应选择 4 MiB 分块，并且最多同时运行 2 个 Bilibili 下载任务；实际速度仍取决于 Bilibili 分配的 CDN 和网络路由，客户端优化不保证绕过平台侧限速 |
| 视频不可用或 404 | 在浏览器中确认链接仍有效且内容未被删除 |
| 网络连接超时 | 检查本机直连网络和源站可达性后重试 |
| 下载后没有声音或无法合并 | 确认 FFmpeg 已安装并位于系统 `PATH` 中 |
| MP3 下载失败或提示没有音频流 | 确认 FFmpeg 可用；再在浏览器中确认源内容确实包含可播放的音频 |
| yt-dlp 突然无法解析平台 | 按安装章节主动切换 `requirements-update.txt` 上游通道并重启服务后重试 |
| Web 页面打不开 | 确认 `python app.py` 已启动且终端无报错，访问 `http://127.0.0.1:8233` |
| Web 进度出现控制码或乱码 | 重启 Web 服务并强制刷新页面；新版会在后端清除 yt-dlp 的终端颜色控制码 |
| Web 端口被占用 | 修改 `app.py` 中的 `WEB_PORT = 8233` 后重新启动服务 |

## 八、退出状态（命令行模式）

- 所有任务成功：退出码 `0`
- 任一任务失败或没有合法链接：退出码 `1`
- 用户通过快捷键取消交互：退出码 `130`

## 开发验证

安装项目依赖后，使用 Python 3.10+ 和 Node.js 22（JavaScript 回归脚本需要 Node），在项目根目录运行；真实音频提取测试还需要 FFmpeg 和 ffprobe：

```bash
python -m unittest discover -s tests -p "test_*.py"
```

真实 Chromium 浏览器回归另行安装开发依赖与浏览器：

```bash
python -m pip install -r requirements-dev.txt
python -m playwright install chromium
python -m unittest discover -s tests/browser -p "test_*.py"
```

GitHub Actions 配置覆盖 macOS / Windows 与 Python 3.10 / 3.13，运行单元测试、JavaScript 回归和浏览器测试。平台下载测试使用模拟响应，不验证真实平台连通性或下载速度。本地音频测试会生成小视频并调用真实 FFmpeg/ffprobe，验证默认音轨选择、无重编码提取、MP3 和浏览器下载；缺少这些程序时相关测试会跳过。CI 会显式安装并检查 FFmpeg/ffprobe，再运行媒体与浏览器测试。

## 合规说明

本工具仅供学习及下载用户本人拥有权利、已获授权或平台允许下载的视频或音频内容。请遵守 YouTube、Instagram、Bilibili 的服务条款及所在地法律法规。不得使用本工具绕过 DRM、访问控制或下载无权使用的受版权保护内容。

## 网络连接方式

当前项目使用**直连**：下载、合集预览、字幕/弹幕及 Bilibili 极速模式均不继承代理。启动时仅在项目进程内清除 `HTTP_PROXY`、`HTTPS_PROXY`、`ALL_PROXY`、`FTP_PROXY`（含小写形式），并设置 `NO_PROXY=*`，避免旧的本地代理地址影响 FFmpeg、aria2 等子进程。不会修改系统设置、终端配置文件或其他应用。更新后请重启已运行的 GTD 服务。此设置不关闭系统 VPN 或透明代理，也不能保证所有源站在当前网络可达。
