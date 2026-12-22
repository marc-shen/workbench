# 日常维护

[返回项目说明](../README.md) · [多设备同步](sync.md) · [Software 规范](Software.txt)

本文命令默认使用个人安装 `~/Software`，并在 `~/Software/config/workbench` 内执行。源码编译、软件升级和 Git 拉取是独立操作。

Steam Deck 网络组件用 `workbench profile apply --only network` 部署，检查用
`workbench system check steamdeck`；本机 sudo 授权用 各网络组件的 `apply`。
完整流程及不保存订阅的边界见 [网络客户端说明](steamdeck-network.md)。

Zsh 的自定义补全由 `shell/completions/` 管理，随 profile 部署加载。
支持 `deck-network` 的服务/操作、`workbench` 的模块/操作及 `./bootstrap.sh` 的基础参数、
`software-app` 的工具名/本机版本/程序，以及 `deck-build` 后的命令补全。
Tab 选择时只读取本机清单和目录，不会联网或执行管理操作。
已有终端更新后运行 `source ~/.zshrc`；新终端自动加载。

## 选择合适的操作

| 目标 | 命令 | 操作范围 |
|---|---|---|
| 查看整机安装计划 | `workbench system install --plan` | 列出将执行的模块操作；不下载或安装 |
| 检查入口和插件目录 | `workbench profile check` | 只读；不等于完整功能测试 |
| 快速同步 | `workbench profile upgrade` | 快进拉取、部署、补齐缺失依赖并检查 |
| 部署当前 checkout | `workbench profile apply` | 部署配置、补齐缺失依赖、验证语言服务；记录状态，不重启后台 |
| 预览配置变化 | `workbench profile plan` | 根据本机上次部署快照报告变化，无网络和写入 |
| 仅部署配置 | `workbench profile apply --config-only` | 不安装依赖，不启动 LSP 验证 |
| 仅执行旧链接流程 | `workbench profile link` | 链接配置，必要时备份；不记录部署状态 |
| 只重新部署 Shell 配置 | `workbench profile link --only shell` | 不部署 Emacs 配置 |
| 只重新部署 Emacs 配置 | `workbench profile link --only emacs` | 不替换 Zsh 配置 |
| 安装或更新指定基础工具 | `workbench fd upgrade` / `workbench ripgrep upgrade` | 按当前清单解析版本，验证后切换入口 |
| 更新管理器及指定基础工具 | `wb providers upgrade && wb fd upgrade && wb ripgrep upgrade` | 先更新 Pixi/uv，再更新指定工具 |
| 仅更新官方管理器 | `workbench providers upgrade` | Pixi、uv；不更新其他工具 |
| 更新 Zsh 插件和管理器补全 | `workbench fzf-tab upgrade` | 上游 Git HEAD，拒绝覆盖脏插件工作树 |
| 安装/升级默认 Python CLI | `workbench fortls upgrade` / `workbench basedpyright upgrade` / `workbench ruff upgrade` | 默认 fortls、basedpyright、ruff；额外包可通过参数指定 |
| 升级语言服务 | 各语言工具组件的 `upgrade` | 当前配置支持的 LSP 和 Ruff |
| 检查软件更新 | `workbench system update` | 只检查版本并保存结果 |
| 执行确认的更新 | `workbench system upgrade` | 只执行报告中有变化的组件、必要依赖和检查 |
| 维护完整安装环境 | `workbench system upgrade --all` | 管理器、基础 CLI、平台依赖、插件、语言服务、配置与末尾检查 |

`workbench system update` 不执行安装，`upgrade` 使用有效的检查结果；未知或手动项目不自动执行。日常检查跳过 Ollama。日常升级和旧版 `--all` 跳过 Ollama、AI 助手、手柄、Emacs 和 Tailscale。全量升级用 `wb system upgrade all`。可用 `wb <组件> upgrade` 单独升级，或用 `wb ai-agent upgrade` 升级所有 AI 助手。可选科研环境由 scientific 方案管理。需要强制重装 Pixi 基础工具时使用 `workbench fd upgrade --reinstall`。

`--only` 控制配置部署范围，**不是 install/upgrade 的软件过滤器**。

## 版本、依赖和目录

稳定入口在 `Software/bin`；自动安装的应用通常在 `apps/<名称>/<版本>`，`current` 指向选定版本。重建可能带有 `-r<时间戳>` 后缀。安装配方、锁文件和收据属于本机实际安装记录，目录名不应限制未来升级。

```sh
software-app list
python3 libexec/software.py list
python3 libexec/inventory.py --system --output ~/Software/docs/installed.json
```

第一条列出应用目录，第二条列出具有 current 收据的应用，第三条导出应用来源、依赖、插件提交、uv 收据和系统包列表。快照覆盖安装器可识别的内容，不枚举所有项目环境、游戏或手工安装文件。

新环境应在最终目录安装。不要直接移动已安装的 Pixi 环境，或对版本目录里的管理器执行原地 self-update；它们可能含绝对路径，且会造成目录名与实际版本不符。

## Emacs 后台

`em`、`ec` 使用当前用户的默认 `server`。客户端在连接失败时尝试启动已有的用户服务；首次使用前应执行 `workbench emacs apply service` 创建服务定义。此命令不会为了配置更新终止已运行的 daemon。

**重启前先保存所有需要保留的缓冲区。** `ec` 的 `C-x #` 结束客户端编辑等待，并不会关闭后台。

### Emacs 文件比较

```sh
ediff old.txt new.txt
ediff "旧文件.txt" "目录/新 文件.txt"
```

`ediff` 接收两个可读的本地文件，支持相对路径；通过 `em` 复用当前后台，图形模式打开后返回终端，无图形环境时使用终端界面。配置默认左右比较，并把控制面板保留在同一个 Emacs 窗口中。`ediff --help` 查看命令格式。

也可以在 Emacs 中执行 `M-x ediff-files` 选择文件，或用 `M-x ediff-buffers` 比较已打开的缓冲区。在 Ediff 控制面板中，`n` / `p` 切换差异，`a` 将当前差异从 A 复制到 B，`b` 从 B 复制到 A，`w a` / `w b` 保存，`?` 查看帮助，`q` 退出比较。修改文件缓冲区后需要保存才会写入磁盘；终端客户端比较结束后可用 `C-x 5 0` 关闭客户端 frame，返回 shell。

新增命令的设备同步：更新 profile 后运行 `workbench profile link --only emacs`。已有 daemon 可执行 `M-:` 输入 `(setq ediff-window-setup-function 'ediff-setup-windows-plain ediff-split-window-function 'split-window-horizontally)`，让后续比较立即使用新布局，无需重启。

### Emacs 终端输入

`emacs` 是原生程序入口；`em` / `ec` 连接已有后台。原生 Emacs 和 emacsclient 不会自动把标准输入当作待编辑文本；本仓库的 `em` / `ec` 包装脚本提供此功能：

```sh
em file.txt other.txt             # 打开多个文件
em +42:8 file.txt                 # 跳到第 42 行、第 8 列
em .                             # 浏览当前目录
ls -la | em                      # 输出作为文本导入，不是目录浏览器
git diff | em                    # 导入差异文本
printf '你好\n' | ec              # 导入并等待 C-x #
em --stdin < output.txt           # 显式读入 stdin；单独的 - 也可以
```

无参数且 stdin 为管道或普通文件时自动导入，也可只传一个 `--stdin` / `-`。带文件名或其他参数时仍按普通客户端参数处理；`--stdin` 不与其他参数混用。交互式无参数 `em` 仍打开当前目录。导入要等上游输出结束，因此持续运行的日志流应先截取有限内容。

每次导入都会创建独立、可编辑的 `*stdin*` 文本缓冲区（重名时加编号），不关联源文件；用 **`C-x C-w`** 另存为文件。临时传输文件权限为仅本人可读写，后台读入后立即删除。`ec` 用 **`C-x #`** 结束等待，导入的缓冲区仍保留；不会把编辑结果输出回 shell，若需将结果继续传给别的命令，请先保存到文件。

没有图形环境时，脚本读完管道后从 `/dev/tty` 接收键盘输入；此时 `em` / `ec` 都等待 `C-x #`。需要有控制终端（SSH 可分配 PTY）。`emacs` 本身的入口和启动参数不变，推荐用 `命令 | em` 共享当前后台。

### Linux：Fedora、Steam Deck、Ubuntu / Debian

```sh
systemctl --user status emacs
systemctl --user restart emacs
emacsclient --eval '(list emacs-version (daemonp) init-file-had-error)'
```

后台可能需要几秒加载配置；如查询尚未成功，查看日志后稍后重试：

```sh
journalctl --user -u emacs -n 80 --no-pager
```

如果服务定义有变化，先运行 `workbench emacs apply service` 更新定义，再重启。

### macOS

后台卡住时，可以右键 Dock 中的 **Emacs Client → 强制重启 Emacs 后台…**。确认后会强制终止当前用户的 `org.gnu.emacs.daemon`，清除等待中的打开请求，再启动后台并打开新窗口；未保存的修改会丢失，磁盘上的文件和配置保留。恢复操作独立于普通打开队列，避免被卡住的 emacsclient 阻塞。

正常重启使用 `M-x my-restart-emacs`。macOS 上仅当当前 PID 确认归属 `org.gnu.emacs.daemon` 时，命令才采用 launchd 重启流程：完成保存及退出确认、正常退出旧进程、通过后台服务启动新版，再自动打开并聚焦客户端窗口。独立辅助进程只在确认退出后启动，等待旧 PID 消失，不会强杀进程；取消退出不会留下重启任务。此流程不使用 Emacs 内置的原进程重新执行，因此会经过运行时升级检查。Linux 的 systemd 分支及独立 Emacs 的重启方式保持不变。

macOS 使用统一的 `~/Applications/Emacs Client.app`：原生 Emacs 后台和 Client 启动器共用同一个应用包与标识，Dock 只保留 Client 一个入口。后台保持普通应用模式，提供原生菜单栏；启动器作为 accessory 辅助进程打开窗口后退出。无需隐藏编辑器的 Dock 图标，也不在补全时切换应用策略。

关闭最后一个编辑窗口后，后台继续运行，Dock 图标保持运行状态；再次点击图标会打开客户端窗口。`dock-resident.dylib` 阻止原生 Emacs 在关闭最后一个图形终端时切换到禁止显示应用的状态，并避免重复设置策略影响补全焦点。此行为只用于统一版后台；真正退出后台时会解除限制。

运行时升级入口固定为 `~/Applications/Emacs Client.app/Contents/Runtime/Emacs.app`。初次部署在这里建立指向 `/Applications/Emacs.app` 的符号链接；以后 Homebrew 更新原版后，保存工作并重启 Emacs 后台即可自动同步。也可以在 Finder 中显示 Client 的包内容，进入 `Contents/Runtime`，先移除旧链接或旧应用，再放入新版完整的 `Emacs.app`（名称必须保持一致）。支持真正的符号链接，不支持 Finder 替身；替换链接时不要进入其目标目录覆盖 Homebrew 原版。

`libexec/emacs-daemon` 在后台启动前比较内嵌入口的签名信息。有变化时先在临时目录校验、组装并签名，再切换整个统一包；准备失败保留原运行文件并报告错误，不偷偷启动其他版本。旧包保存在 `~/Software/backups/emacs-runtime-*`。输入的上游应用不会被修改；复制的应用继续保存在包内，链接继续指向外部应用。后台运行期间替换入口不会重启会话；保存工作后使用 `M-x save-buffers-kill-emacs` 退出后台，launchd 会启动新版，再点击 Client 打开窗口。首次准备可能需要几十秒。

为保持单一应用身份，执行文件仍位于外层统一包；内嵌 `Emacs.app` 是升级来源。外层会保存约 500 MB 的运行副本；直接放入完整应用会再占用一份空间，符号链接则不需要这一份。运行文件及升级备份不进入 Git。上游应用采用严格签名校验，外层采用普通深度校验（严格模式不允许指向包外的符号链接）。准备工具使用本机 `/usr/bin/python3`、`ditto` 和 `codesign`，不需要每次运行仓库部署或编译启动器。配置重新部署会保留用户选择的升级来源。

Dock 和 `em`、`ec` 使用统一后台；受部署管理的 `emacs`、`emacsclient` 链接也改为指向统一包内的对应程序，因此不再固定调用 Homebrew 原版。`emacs` 仍是直接启动程序，不是客户端命令。自定义 `EMACS_BINARY` 仍优先于统一包，并绕过这一自动更新逻辑。

统一 Dock 右键菜单的 `New Frame` 通过 `activate-emacs --new-window` 创建客户端窗口，并明确激活应用、选中新窗口及提升窗口层次；没有现存窗口或正在使用其他应用时也走同一流程。菜单还提供“强制重启 Emacs 后台…”；恢复确认在独立辅助进程中运行。若后台完全卡住，无法打开其 Dock 菜单，可从终端执行 `open -n "$HOME/Applications/Emacs Client.app" --args --restart` 打开同一恢复确认。关闭全部编辑窗口后，再点 Client 图标会重新打开客户端窗口。

`init-macos-dock.el` 移除旧的隐藏图标钩子、关闭 accessory guard，并安装统一的恢复菜单。Rime 为 `local.marcshen.emacs-client` 保留与原 `org.gnu.Emacs` 相同的英文默认和非内嵌预编辑设置。

`tests/test-emacs-macos-dock.el` 覆盖原生菜单栏和补全焦点；`tests/test-emacs-client-bundle.el` 验证统一应用身份与恢复菜单；`tests/test_emacs_client_bundle.py` 验证打包时原生运行时、元数据和辅助程序都被保留。

点击 Dock 返回 Emacs 会恢复上次选中的编辑窗口，不再自动轮换；新窗口仍从右键菜单创建。新建和恢复窗口都会先完成 Dock 策略设置，再统一激活目标窗口。

输入法由 `init-input-source.el` 和原生 `input-source` 辅助程序管理。Emacs 前台始终使用 Rime（鼠须管）；normal 通过 Squirrel 的 ASCII 通知切回 Rime 英文，insert 不修改中英文状态，可手动按 Shift 切换。不会切到系统 ABC，也不保存、恢复系统英文键盘布局。切回 Emacs 时，normal 回英文、insert 保留 Rime 当前状态。`org.gnu.Emacs/ascii_mode: true` 保持新 Rime 会话的英文默认，不禁用 Shift。

焦点通知去重、延后 0.1 秒并重新检查，失焦或进入 insert 会取消待执行操作；原生辅助程序发送命令前再次核对前台 PID 和当前输入源。只有当前不是鼠须管时才选择 Rime，避免反复重建输入会话；首次选择后等待输入会话就绪再请求英文。使用的是 Squirrel `--ascii` 对应的通知协议，需要鼠须管支持该接口；前台检查限定发送时机，该协议本身不提供按 Emacs 会话寻址的能力。修改辅助程序源码后运行 `bash emacs.d/build-emacs-client.sh` 重新编译并签名。

图形回归测试：在前台 Emacs 中加载 `tests/test-emacs-input-source-live.el`，运行 `profile-input-live-jk-i-keeps-rime`。它检查三轮 `jk → i` 中输入源始终为 Rime、normal 为 Rime 英文，以及 insert 中手动切换中文后不会被窗口通知重置。

如果底部仍有输入提示（例如多光标的 `Mark regexp in region:`），但焦点已回到主 buffer，按 `C-]` 可以取消当前递归输入。`init-keymap.el` 也将普通 `C-g` 映射为 `my-keyboard-quit`：在这种焦点离开 minibuffer 的情况下取消输入，否则保持普通取消行为。Corfu、Vertico 等模式自己的 `C-g` 绑定仍然优先；不需要关闭窗口或重启后台。

查看状态：

```sh
launchctl print "gui/$(id -u)/org.gnu.emacs.daemon"
```

仅重启进程、继续使用当前已加载的服务定义：

```sh
launchctl kickstart -k "gui/$(id -u)/org.gnu.emacs.daemon"
```

修改了 LaunchAgent 定义时，先运行 `workbench emacs apply service` 写入配置。保存工作后重新登录 macOS，可以重新加载定义；无需为一次普通 Lisp 修改重载整个 LaunchAgent。

### Emacs 本体和包

- Mac 的 Emacs 本体由 Homebrew 管理。
- Fedora / Ubuntu / Debian：`python3 libexec/build-emacs.py --deps system`。
- Deck：`python3 libexec/build-emacs.py --deps pixi`，依赖在应用内部。
- 安装缺少的配置包：`bash libexec/install-emacs-packages.sh`。包安装和本体升级分开维护。

Deck 更新 Emacs 或 vterm/PDF Tools 后，需要按新前缀重建 native 模块：

```sh
bash platforms/steamdeck/libexec/rebuild-native.sh
```

共享完整 `emacs.d` 的源码配置，保留各机自己的 `.so`、`.eln` 和插件安装数据。Steam 游戏模式入口与会话切换限制见 [Steam Deck 说明](Steam-Deck.txt)。

## Markdown 渲染依赖

Markdown 的自定义标题、表格和公式渲染依赖 `markdown-ts-appear` 的
MathJax overlay 接口。目前 `init-package.el` 将该包固定在兼容提交
`0a760125ddf273e52941d43974beef42422656e8`（0.2.1），安装时使用该提交，
配置提供的 VC 升级流程跳过它。上游 0.3.1 已切换为 latex-to-svg，不能
在未迁移 `init-markdown.el` 的情况下直接升级。手动使用 package.el 更新
仍可能绕过这一限制。

公式预览还需要 Node 和 SVG 支持。Node 已加入基础工具清单，已有设备运行
`workbench profile apply` 可补装或从旧 Pixi 安装迁移到 nvm 官方二进制；
Emacs 通过 `Software/bin/node` 使用它。`C-c C-x r` 可切换
live、source 和只读 preview。渲染异常时检查 `*Messages*`，尤其是
`markdown-ts-appear-math--objects` / `--refresh` 缺失和 Node 路径。

代码块高亮不会自动安装可选 Tree-sitter 语法库，避免打开 Markdown 时
被 TOML 等语言的安装对话框阻塞。需要时手动运行
`M-x treesit-install-language-grammar`；已安装语法库仍用于高亮。

`tests/test-emacs-markdown.el` 在已加载本配置的 Emacs 中验证三种模式、
源文本不变、实际 MathJax SVG 输出以及兼容包不被自动升级。

## Node.js、nvm 和 npm

`components/node/component.toml` 固定 Node.js **26.13.0 LTS** 和 nvm **0.41.0**。
nvm 从其官方 Git 仓库安装，再从 `https://nodejs.org/dist` 下载 Node
官方二进制并校验下载校验和；不回退到源码构建或 conda-forge。
npm 和 npx 使用 Node 随附版本（npm 11.20.0），不额外运行 npm 自升级。

```sh
workbench profile apply
# 只安装/修复这组工具：
python3 libexec/software.py tools node

# 新终端自动加载 nvm；当前 Bash/Zsh 也可手动加载：
. ~/Software/env.sh
. "$NVM_DIR/nvm.sh"
nvm --version
nvm use 26.13.0
node --version
npm --version
npm install --save-dev <包名>  # 在对应项目目录运行
```

安装位置：
- nvm 源码：`~/Software/apps/nvm/0.41.0`
- nvm 数据和各 Node 版本：`~/Software/data/nvm/versions/node/`
- 固定入口：`~/Software/bin/node`、`npm`、`npx`
- Node 安装记录：`~/Software/apps/node/current/receipt.json`

Zsh 自动加载 nvm；Bash 可用上述两条 source 命令。`nvm use` 只切换当前
终端，`nvm alias default <版本>` 改变新终端默认值；后台 Emacs 的稳定
入口仍由 profile 清单管理。更改清单后运行安装命令会重新设置默认版本。
已有正确安装的 `apply` 不重新下载。升级 Node 时修改清单中的版本，
再运行 `workbench node upgrade`。

全局 npm 包安装在对应 nvm 版本下，不需要 sudo，不设置 npm 的 `prefix`。
各版本的全局包不自动迁移。旧 Pixi Node 保留供回退，但命令入口已切到 nvm。
这些文件都在用户目录内，Steam Deck 不需要解除系统只读。

## 编译器和复杂环境

先查看本机模块，不假设另一台机器的安装版本也存在：

```sh
module avail
module list
```

可选的 Linux GCC/G++/GFortran 配方：

```sh
python3 libexec/install-gcc.py
module load gcc/current
gcc --version
gfortran --version
module unload gcc
```

该配方也发布稳定的 gcc/cc/g++/c++/gfortran 命令入口；`module load` 用于设置 `CC`、`CXX`、`FC` 等完整环境。macOS 使用系统 Clang 或已有 Homebrew GCC，不能运行这个 Linux 配方。

创建独立项目工具环境，不向全局 PATH 发布项目 Python：

```sh
software-app create experiment-tools 1 python numpy scipy
software-app run experiment-tools 1 python --version
software-app module experiment-tools 1
module load experiment-tools/1
module unload experiment-tools
```

这里 `1` 是你为环境选择的目录标签。`create` 要求新目录；`module` 不覆盖已有模块文件。若显式使用 `software-app select` 发布命令，遇到已有全局入口会拒绝覆盖。

实际 modulefiles 位于 `Software/share/modulefiles`。历史科研程序可能依赖绝对路径，整理时保留的旧路径链接不是重复安装；详细规则见 [Modules 说明](../modulefile.md)。

## 本机设置和终端

通用配置从 checkout 加载；本机覆盖保存在：

```text
~/Software/config/local/env.sh     # Bash/Zsh/服务均可能读取，使用兼容 Shell 语法
~/Software/config/local/zshrc      # 仅交互 Zsh，可放本机集成
```

只放非敏感环境设置或本机需要的私有配置，不提交这些文件。Shell 加载它们的时机不同；环境变量变化后，已经启动的服务不会自动更新。

安装器不改 `/etc/passwd` 或账户登录 shell。`exec ~/Software/bin/zsh -l` 只切换当前终端。已有 Deck 的 Konsole 使用用户 Zsh，交互 Bash 有进入 Zsh 的本机配置；这个历史设置不代表新 clone 会自动修改终端默认项。新机器可在终端应用里设置启动命令 `~/Software/bin/zsh -l`。

## 管理员共享安装（待验证）

```sh
workbench profile plan --scope system --prefix /opt/Software
sudo ~/Software/bin/workbench system install --scope system --prefix /opt/Software
```

`--scope system` 安装公共程序和配置副本，配置系统 Shell 入口；不替换所有用户的 `.zshrc` / `.emacs.d`，也不创建公用 Emacs daemon。共享目录由管理员维护，用户数据仍应保存在各自 Home。

此路径尚未完成端到端验证。个人部署脚本、插件目录和 daemon 默认按个人 Software 前缀查找；接入共享安装时需逐项确认，而非简单复制共享目录。Linux 个人服务使用共享 Emacs 时，原生程序入口可通过本机 `EMACS_BINARY` 指定，例如 `/opt/Software/bin/emacs-real`，但插件与完整用户部署仍需单独核验。

Mac 应由 Homebrew 拥有者先运行 `brew bundle install --file=catalog/Brewfile`；管理员流程不会以 root 安装 Homebrew。SteamOS 共享部署被拒绝，继续使用 `~/Software`。

## 检查、失败和恢复

```sh
cd ~/Software/config/workbench
workbench profile check
command -v git zsh pixi uv fd rg emacsclient
ls -ld ~/.zshrc ~/.emacs.d ~/Software/config/workbench
```

| 现象 | 先检查什么 |
|---|---|
| pull 后别名没变化 | 是否拉到了正确分支；重开终端或 `source ~/.zshrc` |
| Emacs 仍使用旧配置 | 是否只关闭了窗口；确认后台已重启 |
| 命令缺失 | 配置拉取不会安装软件，检查对应安装清单和 PATH |
| fzf-tab 没加载 | 需真实交互 Zsh，后台 `zsh -c` 不会启用相关界面 |
| Modules 命令存在但某个环境没有 | `module avail`；该机器是否安装并生成了对应 modulefile |
| 部署报告 Emacs runtime collision | 对照已有 `~/.emacs.d` 和 checkout 的运行数据，先备份并核对 |
| 更新下载或求解失败 | 检查网络及具体日志；安装器不会因此静默切换来源 |

部署备份位于 `Software/backups/profile-*`，其他安装或迁移过程也可能产生单独备份目录。回退配置时按其中记录恢复对应文件；旧应用若仅保留 lock/receipt，就需要按记录重装，而不能直接从收据恢复二进制。

清理旧版本前确认 `current`、命令入口、native 模块和运行中进程已切换。不要删除 `data`、科研项目或仍被依赖的系统包。移除安装清单中的条目不会自动执行卸载。
