# 日常操作

| 需求 | 命令 |
| --- | --- |
| 按用途查看全部软件 | `workbench` |
| 查看开发环境 | `workbench list --category development` |
| 查看语言运行时 | `workbench list --tag runtime` |
| 查看具体参数 | `workbench node upgrade --help` |
| 更新 Node | `workbench node upgrade` |
| 更新 Python 3.12 补丁版本 | `workbench python upgrade` |
| 更新单个 CLI | `workbench fd upgrade` |
| 更新终端插件 | `workbench fzf-tab upgrade` |
| 检查语言服务协议 | `workbench ruff check --probe` |
| 安装 Emacs 包 | `workbench emacs install packages` |
| 部署 Emacs 服务定义 | `workbench emacs apply service` |
| 重启 Emacs | `workbench emacs restart` |
| 查看代理后台 | `workbench mihomo status` |
| 更新代理订阅 | `workbench mihomo upgrade subscription` |
| 更新代理内核（仓库固定版本） | `workbench mihomo upgrade core` |
| 更新代理网页界面（仓库固定版本） | `workbench mihomo upgrade ui` |
| 修复代理网页 DNS 显示和缓存 | `workbench mihomo fix` |
| 更新 Tailscale（Deck 本机） | `workbench tailscale upgrade` |
| 安装 GCC | `workbench gcc install` |
| 安装 TeX Live | `workbench texlive install` |
| 整机安装/检查 | `workbench system install` / `workbench system check` |
| 检查可用更新 | `workbench system update` |
| 执行已确认的更新 | `workbench system upgrade` |
| 全量升级默认方案软件 | `workbench system upgrade all` |
| 部署本地配置 | `workbench profile apply` |
| Git 更新并部署 | `workbench profile upgrade` |
| 管理安装后端 | `workbench providers list` |
| 新增独立组件 | `workbench components create my-app` |

`update` 只检查可用更新，`upgrade` 执行升级。帮助中的 `<参数>` 必填、`[参数]` 可选、`...` 可重复。
终端自动配色；NO_COLOR、TERM=dumb、管道和重定向禁用配色。JSON 与补全输出始终无颜色。
执行用 `[1/3]`、`[OK]`、`[PENDING]`、`[FAIL]` 表示进度和结果，安装日志移除 ANSI 颜色码。

默认情况下，`wb system update` 只列出可升级、需要补装或需要确认的项目。整机升级会跳过“单独升级”里的项目。用 `WB_VERBOSE=1 wb system update` 查看单项升级命令和完整统计，或用 `wb system update --json` 查看所有项目的结构化结果。

`wb system upgrade` 每个升级目标保留一行结果。依赖准备、等待、重试和验证进度在当前行刷新。内置下载器只在能确定总大小时显示百分比。安装器的依赖列表、证书链和逐步输出写入日志。授权、警告和错误仍会显示。

在 macOS、Steam Deck、Fedora、Ubuntu 和 Debian 上，升级 CrossDesk 和 Ollama 时会检查运行版本，自动重启空闲且仍在用旧版的托管进程。原本关闭的程序保持关闭。发现可能的远程会话、模型占用或其他活动连接时，会显示 `[PENDING]` 并继续其余升级，最后返回 2。可用 `wb crossdesk check` 或 `wb ollama check` 复查，等空闲后按提示重启。仅执行 `update` 或 `check` 不会重启程序。

通过 SSH 或在 Steam 游戏模式下执行升级和 `wb crossdesk restart` 时，空闲的 CrossDesk 可以在原图形会话重开。Linux 会先验证原显示可用，通过 SSH 或 Steam 操作时由临时的用户级 systemd 服务启动，避免 SSH 断开影响应用。检测到远程桌面连接、连接正在排队或原图形会话不可用时，保留原进程并显示 `[PENDING]`。Linux 上的 Ollama 通过用户级 systemd 的 `try-restart` 刷新，独立于图形会话。

日志位于 `~/Software/logs/workbench-*.log`，保留安装器输出的命令、下载进度、续传记录、错误和步骤退出码。升级失败时会显示日志路径。需要在终端查看全部步骤和原始输出时，可用 `WB_VERBOSE=1 wb system upgrade`。

彩色终端可选用 Rich 绘制进度条。没有 Rich 时自动使用标准库，离线启动和补全不受影响。要在另一台机器上启用 Rich，可在准备好托管 Python 后运行以下命令。

```sh
~/Software/bin/uv pip install --python ~/Software/bin/python3 \
  --target ~/Software/data/workbench/terminal --only-binary :all: rich==14.3.4
```

```sh
workbench --help
workbench fd upgrade --plan
workbench --platform ubuntu system install --plan --json
NO_COLOR=1 workbench list
```

组件 TOML 修改后，帮助和补全即时读取；终端补全脚本更新后可重新打开终端或 source ~/.zshrc。
system update 仅保存更新检查结果；system upgrade 执行确认有变化的项目。未知项目不会自动执行。`system upgrade` 和 `system upgrade --all` 均跳过 Ollama、AI 助手、手柄、Tailscale 和 Emacs。日常检查也跳过 Ollama。要包含这些组件，请用 `wb system upgrade all`。可用 `wb ai-agent upgrade` 一次升级所有 AI 助手，或单独运行 `wb opencode upgrade`、`wb codex upgrade`、`wb claude-code upgrade`、`wb tailscale upgrade`、`wb emacs upgrade runtime` 或 `wb emacs upgrade packages`。日常同步配置使用 `wb profile upgrade`。
