# Workbench 3

macOS、Steam Deck、Fedora、Ubuntu 的个人工作站管理工具。
每个软件是一个独立组件，使用 TOML 声明分类、依赖和安装方式；运行记录使用 JSON。
框架要求 **Python 3.12+**，默认使用 uv 管理的 **Python 3.12**，无需 PyPI 框架依赖。

## 从零安装

```sh
git clone https://github.com/marc-shen/workbench.git ~/Software/src/workbench
cd ~/Software/src/workbench
./install.sh
```

`install.sh` 补齐系统引导前提，准备 Python 3.12，再执行整机安装与检查。
macOS 初次安装需要 Apple Command Line Tools；整机安装在终端验证一次 sudo，并在任务期间自动续期。
macOS Tailscale 新安装可选择用途：个人使用默认官网图形版（`wb tailscale install --mode=personal`），
服务器使用登录前即可运行的 `tailscaled`（`--mode=server`）。已有安装和后续更新沿用原模式，首次授权使用 `wb tailscale apply`。
两种模式的授权与迁移方法见 [macOS 网络说明](docs/macos-network.md)。Linux 的原生依赖可能需要 sudo。
Tailscale（macOS/Steam Deck）首次配置默认关闭接受 DNS、提供出口、使用其他出口；之后保留用户选择。
用 `wb tailscale show` 查看实际值，用 `wb tailscale set --accept-dns=false --advertise-exit-node=false --exit-node=false` 关闭这三项。
仅访问远端局域网可用 `wb tailscale set --accept-routes=true --exit-node=false`，互联网仍由本机 Mihomo 分流。
Mac 使用出口节点前会检查托管 Mihomo 的实时 TUN 状态，避免两者争用路由导致网页无法访问。
SteamOS 保持只读，应用、Python 和编译环境安装在用户目录。Tailscale 登录由本机用户完成。
Mihomo 无订阅也会完整安装并提供本机/Tailscale 控制页面；之后填写 `Software/config/mihomo/subscription.url` 并运行 `wb mihomo upgrade subscription` 生效。

macOS 完整安装包含 WezTerm、BetterDisplay、Maccy、Ice（`jordanbaird-ice`）和 Keepresso（作者的 Homebrew tap：`gyorgysh/keepresso/keepresso`，要求 macOS 14+），另提供可选的完整版 MacTeX（含图形应用）。
所有支持平台（macOS、Steam Deck、Fedora、Ubuntu、Debian）的完整安装都包含 CrossDesk，
从 [官方 GitHub Releases](https://github.com/kunkundi/crossdesk/releases/latest) 自动选择最新正式版与对应架构，并校验 GitHub 提供的 SHA256。
macOS 使用官方 PKG（验证签名与 Gatekeeper，复用终端 sudo 授权），Ubuntu/Debian 使用官方 DEB，
不默认安装其推荐的大型 CUDA 工具包。Fedora/Steam Deck 将同一个官方 DEB 解包到 `Software/apps/crossdesk`，
用独立 Pixi 环境提供运行库，并创建应用菜单入口，不修改 SteamOS 只读系统。
首次使用从应用菜单打开 CrossDesk，按系统提示授予屏幕录制、辅助功能等权限。

升级后会核对 CrossDesk 进程实际加载的文件。程序原本关闭时保持关闭。只有一个旧实例且能确认空闲时，才会请求退出并重新打开。
通过 SSH 或在 Steam 游戏模式下也可以重启。macOS 通过原登录服务重开。Linux 先验证原进程使用的本机 X11 或 Wayland 显示，再在原图形会话启动，保留 `--autostart`、Gamescope 和缩放设置。通过 SSH、Steam 或不同会话操作时使用临时的用户级 systemd 服务，断开 SSH 后仍可运行。
发现可能的远程桌面连接、原显示不可用或无法确认进程归属时，保留原进程并提示稍后处理。连接检查允许空闲的监听端口和一条通往 9099 端口的信令连接，无法保证识别所有会话。自定义启动参数或多个实例请手动重开。

Steam Deck 游戏模式下，请让 Steam 快捷方式指向 `~/Software/bin/crossdesk`。
启动器在 Gamescope 下默认设置 `WINIT_X11_SCALE_FACTOR=1`，避免连接窗口因自动缩放超出屏幕。
已有安装可执行一次 `wb crossdesk install` 刷新原版启动器，再重新打开应用。桌面模式和手动设置的缩放值保持不变。

```sh
wb crossdesk install  # 补齐缺失安装，Steam Deck 同时检查旧版启动器
wb crossdesk upgrade   # 查询并安装官方最新正式版
wb crossdesk check    # 核对运行文件，Linux 同时检查动态库
wb crossdesk restart  # 在原图形会话重启已运行且空闲的实例，支持 SSH
wb crossdesk list     # 查看本机版本与安装位置，不联网
```

WezTerm 由独立组件安装，BetterDisplay、Maccy 和 Ice 由 [macOS Brewfile](platforms/macos/Brewfile) 安装，并纳入平台检查。
Linux WezTerm 更新在 GitHub API 不可用时，自动从官方最新稳定版 Release 网页读取安装包及 SHA256 链接；仍校验下载内容，不使用过期缓存冒充最新版本。下载遇到 HTTP 403/404 会立即报出状态并交给上层处理，网络中断和临时服务器错误仍可重试、续传。
字体也在平台阶段自动安装：`font-meslo-for-powerlevel10k` 提供 Emacs/WezTerm 使用的 `MesloLGS NF`
（常规、粗体、斜体、粗斜体），`font-sarasa-gothic` 提供 Emacs 首选中文字体 `Sarasa Mono SC`。
这些字体在编辑器和终端启动前安装，并随 `workbench platform check` 检查。
字体也可以独立管理（当前支持 macOS），与整机安装共用同一份字体清单：

```sh
workbench font list      # 列出清单和 Homebrew 安装版本
workbench font check     # 检查是否安装，不刷新更新索引
workbench font outdated  # 刷新 Homebrew 索引，显示可用字体更新，不安装软件
workbench font install   # 只补齐缺失字体
workbench font upgrade    # 只更新字体并补齐缺失项
```

MacTeX 使用 [官方通过 CTAN 分发的 PKG](https://ctan.org/tex-archive/systems/mac/mactex)，不经过 Homebrew。
macOS 方案的其他安装与检查全部成功后，弹窗询问是否安装，默认“稍后安装”；SSH 使用终端询问，
非交互运行自动跳过。跳过不影响整机检查，已有完整 MacTeX 也不会重复下载。

稍后可单独安装或检查：

```sh
workbench texlive install
workbench texlive check
```

安装器支持断点续传和下载缓存，校验官方 SHA512、安装包签名及 Gatekeeper，
再通过系统 `installer` 安装；届时可能要求输入管理员密码。
整机 `upgrade` 不触发这个可选安装，更新官方 PKG 使用 `workbench texlive upgrade`。

安装时显示总步骤及耗时；Homebrew 按清单逐项显示 `BREW 当前项/总数`，区分已有跳过、成功与失败，
并实时输出下载和安装详情。进度计数指 Brewfile 中的项目，不包括 Homebrew 自动解析的依赖；
没有新输出超过 15 秒会显示当前任务和已用时间，不估算下载百分比。
日志路径在安装开始时显示，默认保存在 `~/Software/logs/workbench-*.log`。
失败后修复问题并重跑原命令，`install` 会跳过已安装项。

仅准备基础目录、Python 和安装后端：

```sh
./bootstrap.sh
. ~/Software/env.sh
workbench system install
```

引导种子可运行在系统 Python 3.9+ 上，通过 uv 安装托管 Python 3.12 后重新执行；
Workbench 本身始终要求 3.12+。`Software/bin/python`、`python3` 指向托管版本，系统 Python 不替换。
`--offline` 不下载，仅复用已有兼容解释器；`--plan` 不写入、不下载。

## 软件组件与分类

```sh
workbench                         # 按用途分组列出软件和管理命令
workbench list --category development
wb list --category ai-agent
workbench list --tag runtime
workbench node check
workbench fd upgrade
workbench fzf-tab upgrade
workbench ruff check --probe
workbench emacs restart
workbench mihomo upgrade subscription
workbench mihomo upgrade core  # 内核：仓库固定版本
workbench mihomo upgrade ui    # 网页界面：仓库固定版本
workbench mihomo fix          # macOS/Steam Deck/Fedora/Ubuntu/Debian：恢复网页 DNS 兼容层和缓存
workbench mihomo fix network  # Steam Deck/Fedora：修复已有用户服务的 DNS 与 TUN 域名分流
workbench gcc install
workbench texlive install
```

| 分类 | 内容 |
| --- | --- |
| cli | fd、ripgrep、jq、bat |
| terminal | WezTerm、Zsh、fzf、Starship、zoxide 与 Shell 插件 |
| development | Python、Node、编译器、LSP、检查工具和可选 MCP 工具 |
| ai-agent | Claude Code、OpenCode、Codex CLI |
| editors | Emacs、Helix |
| network | Mihomo（含 MetaCubeXD）、Tailscale、CrossDesk |
| latex | TeX Live |
| fonts | 工作站字体（macOS） |
| input | Xbox 手柄遥控（macOS） |

每个软件只有一个主分类，可拥有多个标签。分类用于显示与筛选，依赖直接指向组件。
`ai-agent` 同时提供分组操作入口，可以通过 `wb ai-agent install` 安装其中的三个工具。
Homebrew、dnf、apt、uv、Pixi、nvm 是安装方式，不作为软件用途分类。
Environment Modules 的 `module load/list/unload` 保持原有含义。

## macOS 的 WB 菜单栏

点击屏幕顶部的 **WB** 查看 Tailscale、Mihomo、Xbox 手柄、Emacs、CrossDesk 和 Ollama 的状态。
展开子菜单可打开对应应用或面板，以及启动、停止和重启服务。网络模式和节点仍在原客户端里设置。
菜单打开时异步刷新，每分钟自动检查一次。退出菜单栏会保留各服务的运行状态。

```sh
workbench menubar install   # macOS 完整安装已包含
workbench menubar start     # 打开 WB
workbench menubar status    # 在终端查看菜单栏及六项服务
workbench menubar enable    # 可选，从下次登录时自动打开
workbench menubar disable   # 取消登录启动
workbench menubar restart   # 更新菜单栏后重新打开
workbench menubar stop      # 仅退出 WB
```

菜单复用当前 Software 目录、服务定义及现有 Workbench 命令。个人版 Tailscale 的连接和断开沿用已有 VPN 授权。
Mihomo 和服务器版 Tailscale 的启停会打开终端运行对应命令，按原流程验证管理员权限。
打开 Mihomo 面板、查看状态和管理普通用户服务均无需给 WB 授予辅助功能权限。
Emacs 的停止和重启会关闭窗口，请先保存文件。Ollama 入口打开本机 API 地址。

### 更新与升级

日常更新在 **WB → 更新与升级** 中按顺序选择「检查整机更新」「预览整机升级」「升级整机…」。
分别对应 `wb system update`、`wb system upgrade --plan` 和 `wb system upgrade`。
整机检查会保存报告。升级前会再次确认，沿用 CLI 对报告有效期、安装状态和单独管理项目的检查。
悬停只展开菜单。更新操作优先在 WezTerm 新窗口中执行，查看结果后按回车关闭窗口。
没有安装 WezTerm 或无法启动时，自动使用系统「终端」。命令执行失败时不会换终端重试。需要管理员验证时在终端完成。

需要连同 Ollama、AI 助手和网络组件一起升级时，选择「预览全量升级」，确认范围后点「全量升级…」。
也可以在各服务自己的子菜单中检查更新或升级。Mihomo 分订阅、内核和网页界面，Emacs 分主程序和扩展包。
日常检查跳过 Ollama。手柄升级保留现有授权版本，菜单不提供强制重建。
「Workbench 自身」对应仓库的 `wb self-update` 和 `wb self-upgrade`，需要当前分支有上游。
「WB 菜单栏」从本地源码升级，成功后自动重新打开菜单栏。其余内置组件按用途分组。

### 权限与后台管理

首次在本机终端完成 macOS 整机安装后，WB 会打开一次设置窗口。也可随时在 **WB → 权限与后台管理…** 中打开。
已安装旧版菜单栏的用户先运行 `wb menubar upgrade` 和 `wb menubar restart`。SSH、非交互安装和整机升级不会自动弹窗。

1. 如果需要手柄控制，在窗口中点「启动并检测」。未授权时点「打开手柄菜单」，选择「授权辅助功能…」，只给 **Workbench Gamepad** 开启辅助功能。已经可发送键鼠事件时这一步会自动跳过。
2. 选择下次登录启动的程序。开关分别控制 WB 菜单栏、手柄、Emacs 和 Ollama，立即保存，保留当前运行状态。
3. 点「重新检测」复核状态，或稍后继续。授权以手柄应用实时报告为准。首次设置记录只用于避免重复弹窗，WB 不保存密码，也不代第三方应用申请隐私权限。

```sh
wb permissions setup             # 打开设置向导
wb permissions status            # 查看权限、系统服务安装情况和操作提示
wb permissions check --json      # 自动化复查，0 通过，2 待确认
wb services list                 # 查看各服务、自启配置和定时任务
wb services status mihomo        # 查看内核和三项后台任务
wb services status --json        # 读取结构化状态
wb services enable menubar       # 设置下次登录启动
wb services disable gamepad      # 取消手柄自启
wb services open emacs           # 打开 Emacs Client
wb services start ollama         # 启动用户服务
wb services stop gamepad         # 退出手柄程序
wb services restart mihomo --plan  # 只预览管理操作
```

菜单和命令行共用状态检测及操作入口。服务名可用 `menubar`、`gamepad`、`emacs`、`ollama`、`mihomo`、`tailscale` 和 `crossdesk`。
各操作支持的目标见 `wb services <操作> --help`。CrossDesk 只提供打开和空闲重启。网络模式仍由原客户端管理。
Mihomo 内核的启停保留管理员验证，用户级维护任务继续按原计划运行。
登录开关反映 WB 的启动配置，仍受系统「登录项与扩展」设置约束。关闭 Emacs 或 Ollama 自启后，下次加载时按需启动，进程退出后不自动拉起。
安装在其他目录或自定义的启动配置会标记为「其他配置」，开关不可用。

只读查询不启动服务、不触发授权。已安装但未运行的手柄会显示「尚未检测」。需要手柄时再启动即可。
`wb permissions check` 返回 2 也可能表示自定义登录配置或权限状态未知，可查看 `wb permissions status` 定位。

## 用 Xbox 手柄遥控 Mac

macOS 完整安装包含 **Workbench Gamepad**。旧工作站可单独运行以下命令。

```sh
workbench gamepad install
workbench gamepad start
workbench gamepad status
```

用蓝牙或 USB 连接 Xbox 手柄。将指针移到「WB → Xbox 手柄 → 打开手柄控制菜单」即可展开第三级菜单。
如需授权，点击「打开授权菜单…」，再选择「授权辅助功能…」。单独运行手柄应用时通过手柄图标进入。
在「系统设置 → 隐私与安全性 → 辅助功能」中打开 **Workbench Gamepad**。
只需给手柄应用授权，WB 菜单栏无需辅助功能权限。若授权后键鼠权限未及时生效，运行中的 WB 会复查并自动重启一次手柄应用。
日常安装、升级和修改映射都会保留现有手柄应用的签名。新装默认用右摇杆移动光标，左摇杆全向滚动，RT 点击或拖拽，LT 右击，LB / RB 上下翻页。
**同时按 View 和 Menu 可暂停或恢复**，玩游戏前建议先暂停。按住 X 或 Y 配合十字键控制音量、曲目、亮度和播放。
按 X + Start 打开虚拟键盘，蓝色选框出现后用左摇杆或十字键选键、A 输入、X 退格、Y 空格、B 收起。
按住 X 点按左摇杆（L3）切换右摇杆的慢速和快速档。按住 X 和 Y 再按上下切换标签页，按左右后退或前进。按住 View 用左右选择应用，松开确认。

默认关闭登录启动。其他按键、配置文件、登录启动和退出方式见 [手柄使用说明](docs/macos-gamepad.md)。

## AI 编程 CLI

五个平台的完整工作站方案均包含 Claude Code、OpenCode 和 Codex CLI；
三个组件统一归入 `ai-agent`（AI 编程助手）分类，使用 `wb ai-agent` 查看分组操作帮助。
`base` 保持轻量，也可单独安装这些组件。三个组件均使用官方原生安装器，无需 npm、Node.js 或 sudo：

| 组件 | 官方安装入口 | 渠道与位置 |
| --- | --- | --- |
| `claude-code` | [Claude Code](https://code.claude.com/docs/en/setup)：`https://downloads.claude.ai/claude-code-releases/bootstrap.sh` | `stable`，`~/.local/bin/claude` |
| `opencode` | [OpenCode](https://opencode.ai/docs/)：`https://opencode.ai/v2/install` | V2，`~/.opencode/bin/opencode` |
| `codex` | [Codex CLI](https://learn.chatgpt.com/docs/codex/cli.md)：`https://chatgpt.com/codex/install.sh` | `latest`，入口在 `Software/apps/codex/upstream/bin`；安装载荷由官方管理在 `${CODEX_HOME:-~/.codex}/packages/standalone` |

```sh
wb ai-agent install         # 一次安装 Claude Code、OpenCode 和 Codex
wb ai-agent update          # 只检查三个助手
wb ai-agent upgrade         # 一起升级三个助手
wb ai-agent check           # 检查三个工具
wb ai-agent list            # 查看三个工具的安装状态
wb ai-agent install --plan  # 预览三个安装步骤，不下载或写入

# 也可以单独管理
wb claude-code install
wb opencode install
wb codex install
wb claude-code upgrade
wb opencode check
wb codex list
```

分组操作复用各组件的官方安装逻辑，共用一份执行日志和锁。
完整工作站方案也通过这个分组安装和检查三个工具。
安装或更新中途失败会停止，修复后重跑即可；`check` 会检查全部成员并汇总失败状态。
各组件专有参数仍使用独立命令，例如 `wb opencode upgrade --migrate-v1`。

Claude Code 直接使用 `claude.ai/install.sh` 正常跳转的官方脚本地址，避免应用站点返回地区提示 HTML。
若下载结果仍是 HTML，会显示页面标题并停止，不执行网页内容。
Codex 官网脚本不可用时，自动改用 OpenAI 官方 GitHub 仓库中的安装脚本，
并让该安装器通过官方 GitHub Releases 获取发布包；实际脚本来源记入安装记录。

安装器脚本下载到 `Software/downloads/<组件>/install.sh`，通过 shell 语法检查后执行，
由官方安装器选择平台与 CPU 架构。成功运行 `--version` 后才发布 `Software/bin` 入口与安装记录；
记录包含版本、来源、实际路径与安装脚本 SHA256（用于追溯，不等同于软件签名校验）。
SteamOS 使用用户目录，不关闭系统只读保护。`--prefix` 只改变 Workbench 的入口、日志和记录目录，
Claude Code、OpenCode 和 Codex 配置目录仍遵循官方规则，不伪造 HOME 或迁移账号数据。

`install` 保留已有可用安装，包括 PATH 上已有的其他渠道安装，并补齐 Workbench 入口；
`upgrade` 运行官方原生安装器，切换 Workbench 入口，不卸载其他包管理器安装的副本。
`check` 只验证本地入口和版本，不要求登录；`list` 优先显示上次安装记录。
已有 OpenCode V1 不自动跨版本升级，需显式执行 `wb opencode upgrade --migrate-v1`；
V2 安装后的数据兼容性遵循上游迁移规则。OpenCode 替换可执行文件前保留恢复副本，
安装或启动验证失败时恢复；Claude Code 和 Codex 的版本目录由官方安装器维护。
失败后可以重跑原命令，Workbench 不发布失败安装的新记录。

从 Workbench 入口启动 Claude Code 时关闭后台自动更新，通过 `wb claude-code upgrade` 更新；
直接运行其他入口不受此设置约束。OpenCode V2 默认提示更新，Codex 沿用官方更新机制，
Workbench 不覆盖已有个人更新设置。首次使用分别运行 `claude`、`opencode`、`codex` 完成登录，
账号、API Key、模型与会话数据不进入仓库。

## Ollama 本地模型

macOS、Steam Deck、Fedora、Ubuntu、Debian 的完整工作站方案包含 Ollama CLI；
单独安装、启动和下载 emacs-ask 的默认嵌入模型：

```sh
wb ollama install
wb ollama start
wb ollama pull                     # qwen3-embedding:0.6b
wb ollama pull qwen3:0.6b          # 可选：文档翻译模型
wb ollama status
wb ollama logs
wb ollama stop
wb ollama upgrade
wb ollama check                   # 核对托管服务版本
wb ollama restart                 # 手动重启托管服务
```

从 [Ollama 官方发布页](https://github.com/ollama/ollama/releases/latest) 选择最新正式版，
macOS 使用通用 CLI 发布包（需要 macOS 14+），Linux 支持 x86_64 / ARM64。
校验 GitHub SHA256 后解包到 `Software/apps/ollama`，检查 CLI 成功才切换入口；
旧版本保留。Linux 用用户目录中的 Pixi/zstd 解压，不修改 SteamOS 只读系统。
基础 Linux 发布包支持 CPU 和上游随包提供的 GPU 后端；不额外安装 ROCm、JetPack 或显卡驱动，
Steam Deck 可先使用 CPU，GPU 可用性取决于上游支持及本机驱动。

`install` 保留 Workbench 已安装版本，`update` 只检查版本，`upgrade` 显式升级，不下载模型。
`upgrade` 会核对正在运行的 Workbench 服务。发现旧版且没有已加载模型或活动连接时，会自动重启并核对进程文件和本地 API 版本。
服务原本关闭时保持关闭。忙碌或无法确认空闲时，等任务结束再用 `wb ollama restart`。手动执行该命令会启动尚未运行的服务。
`check` 检查本地 CLI 并核对正在运行的托管服务。`apply` 写入服务定义，不启动或重启进程。
`start` 使用 macOS LaunchAgent / Linux 用户级 systemd，启用后随用户登录启动；
Linux 需要可用的 systemd 用户会话。`stop` 停止当前服务，不取消下次登录启动。
已有其他 Ollama 服务占用端口时不接管；可直接下载模型，或先停止原服务。

Workbench 入口固定使用 `127.0.0.1:11434`，关闭 Ollama 云功能，托管模型放在
`Software/data/ollama/models`。已有外部服务的模型位置仍由该服务决定；不迁移 `~/.ollama`。
模型下载需联网，按需显式运行 `pull`，默认不会随整机安装下载。
模型准备后，在 Emacs 加载常用模式，再运行 `M-x emacs-ask-index`，完成后用 `C-c h` 搜索。

## 统一操作

用 `wb self-update` 比较当前分支和上游提交，不执行 fetch 或 pull。
使用 `wb self-upgrade` 更新当前 `wb` 实际使用的 Workbench Git 仓库，
跟随当前分支配置的上游执行 `git pull --ff-only`。更新后，下次 `wb` 命令即使用新代码。
`wb self-upgrade --plan`（可加 `--json`）只预览步骤，不联网、不写入。
有未提交修改、未跟踪文件、未完成的 Git 操作、detached HEAD、缺少上游或分支分叉时会停止并提示处理方法，
不会自动 stash、reset 或 rebase。源码压缩包安装不支持此命令，需先改用 Git 检出目录。
该命令只更新仓库；部署更新后的配置使用 `wb profile apply`，补齐整机软件使用 `wb system install`。

命令形式：`workbench <component> <action> [<target> ...] [options]`。
`list` 查看，`check` 检查，`install` 补齐，`update` 只检查版本，`upgrade` 显式升级，`apply` 应用配置。
服务组件按实际能力提供 `start/stop/restart/status/logs`。具体选项以操作帮助为准。

```sh
workbench node --help
wb self-upgrade                    # 快进拉取 Workbench 自身更新
workbench emacs install --help
workbench fd update                # 只检查 fd
workbench fd upgrade --plan
workbench --platform fedora system install --plan --json
workbench profile apply            # 部署本地配置
workbench profile upgrade           # Git 快进拉取后部署
workbench system check
workbench system update            # 只检查并保存需要更新的项目
workbench system upgrade           # 执行最近检查确认的更新
workbench system upgrade all --plan  # 预览全量升级
workbench system upgrade all         # 包含 AI 助手、Ollama、Emacs 和网络组件
workbench system upgrade --all       # 旧版免报告流程，仍遵守单独升级规则
```

`wb system update` 跳过 Ollama 的版本查询，会把所有 AI 助手、Tailscale、Emacs 和 macOS 手柄应用放在“单独升级”区。普通整机升级和 `--all` 都跳过 Ollama 和这些组件，包括 Emacs 配置、扩展、服务和 Tailscale 配置。`system install` 和 `system check` 保持原有范围。

`wb system upgrade all` 直接升级当前平台默认工作站方案中的软件和安装后端，无需已有报告。
macOS 和 Steam Deck 包含 Tailscale、Mihomo 内核、网页界面和订阅，网络可能短暂中断。
全量升级保留手柄授权版本，不重复执行首次登录、配置部署或服务启动步骤。可选软件、其他方案和 WB 仓库自身仍单独管理。

| 软件 | 仅检查 | 单独升级 |
| --- | --- | --- |
| Ollama | `wb ollama update` | `wb ollama upgrade` |
| 全部 AI 助手 | `wb ai-agent update` | `wb ai-agent upgrade` |
| OpenCode | `wb opencode update` | `wb opencode upgrade` |
| Codex | `wb codex update` | `wb codex upgrade` |
| Claude Code | `wb claude-code update` | `wb claude-code upgrade` |
| Tailscale | `wb tailscale update` | `wb tailscale upgrade` |
| macOS 手柄应用 | `wb gamepad update` | 日常保留已授权版本，按需[重建应用](docs/macos-gamepad.md#保留辅助功能授权) |
| Emacs 本体 | `wb emacs update runtime` | `wb emacs upgrade runtime` |
| Emacs 扩展 | `wb emacs update packages` | `wb emacs upgrade packages` |

单项升级不依赖整机报告。显式执行 `wb ai-agent upgrade` 会升级三个助手。Emacs 扩展检查使用本机 ELPA 索引，不含 Git 扩展。执行升级时会刷新索引、升级归档和 Git 扩展并补齐配置依赖，不重启 Emacs。

Steam Deck 通过 SSH 执行整机安装或 `upgrade --all` 时，需要本机授权的网络操作会标记为
`DEFER`，继续执行其余步骤，最后列出需要在 Deck 本机 Konsole 执行的命令。
有本机待办时返回状态码 2，并记录 `pending`，不报告整轮全部完成。
在 Deck 本机终端执行包含管理员操作的任务时，workbench 会在第一个步骤之前验证 sudo 授权，并在整轮任务期间续期；密码由 sudo 在终端读取，workbench 不读取或保存密码。已有有效授权时可能不会再次提示密码。非交互执行无法取得授权时立即停止，不等待隐藏的密码输入。
显式运行 `wb tailscale upgrade` 等单项命令时仍执行 SSH 保护检查。
完整整机更新中的 Mihomo 默认刷新订阅；内核与网页界面继续使用各自的显式更新命令。
Tailscale 的“其他设备发布了子网路由，但本机未接受”提示仅作为警告展示，不会阻止更新；workbench 不会为消除提示自动开启 `accept-routes`。登录、服务及其他健康问题仍会报告为待处理。

Linux 的 `wb emacs upgrade runtime` 默认先查询 GNU 最新稳定版，再核对已安装版本、平台、依赖方式、构建选项和启动结果；一致时跳过编译，兼容已有安装记录。新版本、构建配置变化或安装损坏会触发重建。若需强制重新编译（例如更换系统编译工具链后），使用 `wb emacs upgrade runtime --rebuild`。不会因为依赖仓库有新包而自动重编译；Deck 已安装的 Modules 依赖也不会随 Emacs 重复构建。`packages` 更新仍独立执行，运行中的 Emacs 服务不会自动重启。

`system update` 现在只做预检查：读取官方版本信息、比较 Git HEAD，或让 uv/Pixi 查询可用更新，不安装软件、不编译、不部署配置、不重启服务。结果保存在 `Software/data/workbench/updates/`。使用 `--json` 可读取结构化报告；`--plan` 只列出检查范围，不联网。

`system upgrade` 只执行报告中确认可更新或缺失的组件，以及必要的依赖安装和相关检查。执行前检查方案、安装状态和报告有效期（24 小时）；成功使用的报告不能重复执行，需要重新运行 `system update`。实际安装器仍按各组件的版本渠道执行，报告不是安装包版本锁。`system upgrade --plan` 可查看将执行的步骤；`--all` 不依赖报告，执行排除单独管理项后的完整流程，但仍保留各组件自身的跳过和安全检查。

升级中断后，已成功切换的组件会保留。先解决日志中的问题，再依次运行 `wb system update` 和 `wb system upgrade`，让新报告跳过已完成的更新。使用自定义 profile 时，两条命令都要指定同一个 profile。

Pixi、uv 和 CrossDesk 在 GitHub API 不可用时会尝试官方发布页，仍需通过 SHA256 校验。支持续传的下载保留未完成文件，每次最多尝试 16 次，连续 4 次没有新增至少 256 KiB 时提前停止。检查版本元数据最多尝试 4 次，遇到 HTTP 403 等永久错误会提前停止。反复出现 curl 28（超时）或 35（TLS 握手失败）时，请检查当前网络或代理节点。

整机检查默认只列出变化和待确认项。升级时每个软件保留一行结果，详细过程写入 `~/Software/logs/workbench-*.log`。在命令前加 `WB_VERBOSE=1` 可查看[完整输出](docs/workbench.md)。网络失败和缺少可靠版本来源的项目会标为待确认，检查返回状态码 2。已确认的项目仍可升级，单独管理项不会阻塞整机升级。选择性升级不部署配置或启动整机服务。

方案：`base`（命令行）、`workstation`（完整工作站）、`macos` / `steamdeck`（增加平台网络客户端）、
`scientific`（Linux 科研环境，增加 GCC 和 TeX Live）。默认依据主机选择。
Mac 网络部署见 [macOS 网络客户端](docs/macos-network.md)。

终端自动配色并按中英文宽度对齐；`<参数>` 必填、`[参数]` 可选。
管道、重定向、`NO_COLOR` 和 `TERM=dumb` 禁用配色；JSON 与补全数据始终无颜色。
更新补全后重新打开终端或执行 `source ~/.zshrc`。
Zsh 中可用 `wb` 代替 `workbench`，例如 `wb font check`；更新后运行 `source ~/.zshrc` 生效。
`workbench <Tab>` 和 `wb <Tab>` 按框架管理、命令行工具、终端与 Shell、开发环境、AI 编程助手、编辑器、网络、LaTeX、字体分组，
组内按名称排序，仅显示当前平台支持的组件。补全菜单使用双字分组标题和统一的命令列宽，省略描述中重复的命令名。
fzf-tab 按默认 80×24 窗口使用 80% 高度；可输入文字筛选、用方向键滚动，或用 `<` / `>` 切换分组。
子命令只补全其支持的操作、参数和对象；没有对象的命令不再混入当前目录文件。

## 目录与扩展

```text
bin/workbench                    公共入口
lib/workbench/                   发现、校验、依赖计划、执行与输出
components/<软件>/component.toml 软件的唯一声明，可附独立实现脚本
commands/<命令>/command.toml     system/profile/components/providers/platform/self-update/self-upgrade
providers/<后端>.toml            安装后端来源
profiles/<方案>.toml             整机安装与检查步骤
platforms/<系统>/platform.toml   平台信息和原生依赖
catalog/categories.toml          用途分类标签
config/                         编辑器、Shell、终端等原生配置
libexec/                        共享安装与部署实现
examples/components/            可运行的扩展示例
```

```sh
workbench components create my-app          # ~/Software/extensions/my-app
workbench components create my-app --shared # 仓库 components/my-app
workbench my-app install
workbench my-app check
```

本机扩展与仓库组件使用相同 TOML 协议。默认示例分类为 cli，可直接修改标签。
只接受当前 TOML 协议与独立软件命令，不保留旧聚合入口或 JSON 声明兼容。

软件保存在 `Software/apps`，运行数据在 `Software/data`，日志在 `Software/logs`，
私人配置在 `Software/config/local`，订阅在仓库外。Emacs 包和缓存位于 `Software/data/emacs`。
开发检出可以放在 Software 外，通过 `Software/config/workbench` 接入。

更多说明：[架构](docs/architecture.md)、[日常操作](docs/workbench.md)、[配置同步](docs/sync.md)。
源码导出：`python3 libexec/export-source.py /path/workbench-source.tar.gz`；导出包不含运行数据和私人设置。

软件源配置：见 [镜像源与恢复](docs/mirrors.md)，入口为 `workbench mirrors apply`。
