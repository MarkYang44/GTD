---
name: gtd-ui
description: 在 GTD 仓库开发或修改 Tauri 桌面页面、Flask 模板、主题、布局和交互组件时使用。读取设计约束，维护 Tokens，渲染三种尺寸并审查截图，修复后复测。
---

# GTD UI

从含 desktop/ui 和 templates 的仓库根目录执行。

1. 编写任何页面代码前，阅读全文 DESIGN.md 和 design/tokens.json，检查对应组件、样式与测试。以 Apple HIG 为主导，优先系统字体、克制的导航材质和分组列表。列出用户要完成的动作和必须保留的状态。
2. 用项目 Python 环境安装 requirements.txt 和 requirements-dev.txt，执行 `python -m playwright install chromium` 或指定 GTD_TEST_CHROMIUM。执行 `python scripts/visual_review.py --output artifacts/visual/before`。先看问题截图再改代码。新增页面或未覆盖状态要把对应场景加入 scripts/visual_review.py。
3. 优先沿用语义变量，调整设计值时修改 design/tokens.json。运行 `python scripts/visual_review.py --fix` 自动同步生成区、渲染和复查。不要让脚本覆盖手写样式。
4. 打开 artifacts/visual/latest/index.html 和对应 PNG，逐张查看三种尺寸，特别检查中文与英文、明暗、长路径、队列失败、设置和弹层。对照报告中的选择器和宽度查找原因。优先修正网格轨道、最小内容宽度、换行和对齐，保留键盘操作与可见状态。每次修复后重复第 3、4 步，不等用户提醒。
5. 运行 `python -m unittest discover -s tests/browser -p 'test_*.py'` 及相关单测。说明检查过的页面、尺寸、截图目录和剩余限制。不要修改正式标签、部署或覆盖用户安装，除非该任务已授权。
