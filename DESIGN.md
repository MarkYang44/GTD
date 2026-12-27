# GTD 界面设计规范

每次新增或修改页面，先完整阅读本文件、`.agents/skills/gtd-ui/SKILL.md` 和 `design/tokens.json`。先看现有页面的截图，再确定需要改变的布局关系。

## 选型和边界

GTD 为会反复粘贴链接、选择媒体格式、批量下载和整理本地文件的人服务。用户需要在长标题、目录、进度和错误间快速定位任务，同时保留键盘操作。桌面端是 Tauri 2 加原生文件对话框，页面由 WKWebView 和 WebView2 执行。Web 端使用 Flask 模板。两端沿用原生 HTML、CSS 和 ES 模块，避免引入第二套组件运行时。

| 官方指南 | 对 GTD 有用的决策 | 落地边界 |
| --- | --- | --- |
| [Apple HIG Layout](https://developer.apple.com/design/human-interface-guidelines/layout) | 主体系。先展示当前范围与主要动作，按需展开诊断、历史和高级选项。窗口缩小时保留选择和焦点。 | 操作靠近内容，标题、搜索、任务分组形成清晰层级，保留原生标题栏、快捷键与路径选择。 |
| [Fluent 2 Layout](https://fluent2.microsoft.design/layout) | 辅助。借用 4 像素的间距节奏与固定导航加弹性内容区的混合栅格。 | Windows 使用系统字体回退与原生控件，保持同一套语义、布局和 GTD 绿色。 |
| [Material 3 Canonical layouts](https://m3.material.io/foundations/layout/canonical-examples/overview) | 按可用空间调整栏、轨道、面板。[列表与详情](https://developer.android.com/develop/ui/compose/layouts/adaptive/canonical-layouts)适合批次浏览，辅助面板适合补充信息，等权网格适合媒体浏览。 | 宽屏并列批次和详情，窄屏上下排列并限制列表高度。下载队列保持单列，错误和重试紧邻任务。 |

断点是 GTD 按实际文案与控件宽度选择的 CSS 像素值。参考 [窗口大小分类](https://developer.android.com/develop/ui/compose/layouts/adaptive/use-window-size-classes) 的可用空间原则，禁止按设备名称判断。原生桌面窗口下限 680 × 550，手机尺寸为窄屏适配检查，Web 可直接用手机访问。

## Apple 风格如何落地

- 依据 [Sidebars](https://developer.apple.com/design/human-interface-guidelines/sidebars) 与 [Toolbars](https://developer.apple.com/design/human-interface-guidelines/toolbars)，把长期目的地放在低对比中性侧栏。选中行仅用圆角底色突出。标题旁保留搜索，把格式、存储位置和唯一填充主按钮放在输入下方。移动宽度用底部导航，预留安全区。
- 依据 [Lists and tables](https://developer.apple.com/design/human-interface-guidelines/lists-and-tables)，任务沿同一轴排列，以字重、缩进和细分隔线区分组、任务和元数据。设置使用分组行。焦点或悬停显示辅助操作，触屏直接可用。
- 依据 [Materials](https://developer.apple.com/design/human-interface-guidelines/materials) 与 [Color](https://developer.apple.com/design/human-interface-guidelines/color)，仅导航与短时浮层允许半透明和背景模糊，内容保持实色。突出 GTD 绿色、角色和错误语义，避免整页染色。CSS 近似系统视觉，使用系统窗口按钮，不绘制假标题栏。
- 依据 [Typography](https://developer.apple.com/design/human-interface-guidelines/typography)，使用平台字体栈跟随系统语言，不打包 Apple 字体。以下尺寸是为 GTD 中英文及浏览器缩放选定的 CSS 值。

## 视觉约定

- `design/tokens.json` 是可编辑源。字体、色板、间距、栅格、圆角、阴影、组件尺寸及断点均在此维护。优先引用已有语义变量。先修改源再执行 `python scripts/design_tokens.py --fix`，禁止直接改生成区。普通 CSS 变量不能用于媒体查询，脚本会同步带命名注释的查询。
- 系统无衬线用于正文和控件，路径及快捷键用等宽字体，数值采用等宽数字。衬线仅用于 Web 署名等品牌细节。正文 14，控件 13，辅助信息 12，页标题 22。中英文切换允许增高，不得缩小正文挤塞。
- 以 4 为基础。图标邻接用 4、6、8，字段间 12、16，分组间 20、24、32。内容边距从紧凑 12 到宽屏 32。页面标题、输入卡和任务面板共用左边线，阅读宽度设上限。Web 两个等权表单窄屏改一列。
- 主动作使用填充绿和专用前景色。进行中、失败、警告分别用强调、危险和警告语义色，状态同时有文字或图标。保留键盘焦点环、减少动态效果选项。正文对比度目标 4.5:1。
- 桌面常规按钮高 34，主按钮 36，触控主操作至少 44 × 44。面板圆角 16，桌面控件 8，Web 表单可采用较大圆角。弹出菜单和模态层使用浮层阴影。长标题可省略并提供展开入口，目录必须能区分同名项。
- 桌面侧栏在 900 及以下收窄，640 及以下移到底部，批次在 980 及以下改为单列。Web 下载表单在 820 及以下堆叠。窄屏优先保留输入、提交、当前位置和状态，重排次要操作。组件按自身宽度判断换行，避免单个孤立按钮或横向滚动。

- 桌面与 Web 共用 `desktop/ui/media-tools.css` 和同一个编辑器。宽屏左侧预览与时间范围，右侧压缩、裁切和音轨。紧凑窗口改为单列滚动，保留取消、摘要和导出。裁切提供拖动、方向键和精确数值输入，失焦或取消后应返回发起编辑的控件。

## 交付检查

1. 从仓库根目录运行 `python scripts/visual_review.py --output artifacts/visual/before`，新增页面先添加场景。使用 requirements.txt、requirements-dev.txt 和 Playwright Chromium。可通过 GTD_TEST_CHROMIUM 指向本机 Chrome。
2. 修改后运行 `python scripts/visual_review.py --fix`。检查报告和真实截图，逐项看对齐、空白、主次关系、文字裁切、操作遮挡、焦点及明暗主题。桌面、平板、移动都要看。自动检测覆盖几何约束，审美判断由执行者负责。
3. Token 漂移由脚本自动纠正。布局问题由执行本任务的助手修改源组件并再次运行全矩阵，直到通过。禁止以隐藏溢出、删除操作、跳过失败场景或降低检查标准代替修复。保留修改前后证据。环境阻塞时报告未验证范围。
4. 运行相关交互回归。仅使用合成任务与临时数据，不在截图里放真实 Cookie、私有链接或历史。不要把 Chromium 的视口测试描述成实机或双平台原生验证。

## 检查范围与排错

默认视口为 1440 × 900、768 × 1024 和 390 × 844。每个尺寸运行浅色中文、深色英文两组。桌面外壳覆盖空状态、队列、最近目录、失败详情、多选、本地视频、时间范围、裁切与越界提示、音轨选择、批次、设置和合集。Web 覆盖下载、媒体工具、编辑器及指南。其他 Flask 页面可追加 `--web-path /guide`。新增桌面状态时在 `desktop_scene` 和场景表中加入可重复的交互。

| 检查结果 | 自动处理与复查 |
| --- | --- |
| 颜色、尺寸或断点偏离源值 | `--fix` 先重建标记区和命名查询。缺少或重复标记时停止写入。 |
| 标题受挤、搜索提示被截断、操作分行 | 按 `report.json` 中的场景和选择器定位组件，检查最小宽度、文案和栅格。修复后回看相邻宽度及原先通过的状态。 |
| 视觉层级或留白问题 | 比较前后 PNG，检查同级元素对齐、空状态与长文本。保留正常和极端数据，再次运行全套检查。 |

原生桌面与下载、提取页面使用 `desktop/ui/styles.css`、`static/css/index.css`、`static/css/theme.css` 的生成区。新断点在 JSON 中命名，再在查询前标注如 `/* bp:rail */`。同一名称的最小宽度为最大宽度加 1。单独执行 `python scripts/design_tokens.py` 只检查差异。GitHub Actions 在 macOS 和 Windows 的 Python 3.13 任务运行 Chromium，保留报告 14 天。
