# Emacs embr 配置归档

原始 [init-browser.el](init-browser.el) 保留了 Python 环境安装命令、浏览器设置和键位。
此目录不在 Emacs 启动加载路径中。当前配置保留了普通链接的系统浏览器行为。

原来的 `my-vc-packages` 包含以下条目。

```elisp
(embr . "https://github.com/emacs-os/embr.el")
```

本机归档时使用的上游提交为 `2b6725d636cbb6f2c161efeba37d3685a63d94fb`。
以下是旧配置的使用说明和键位快照。

## 浏览器（embr）

embr 用无头 Chromium 渲染网页，把画面贴进普通缓冲区。
Emacs 的普通网页链接默认使用系统浏览器；需要内置浏览器时使用下面的专用入口。

| 快捷键 | 功能 | 来源 |
| --- | --- | --- |
| `C-c b b` | 打开 embr，并提示输入网址或搜索词 | 自定义配置 |
| `C-c b i` | 用一次性的隐身会话打开网址 | 自定义配置/embr |
| `C-c b ?` | 查看 embr 已安装了哪些组件 | 自定义配置/embr |
| `C-c C-l` | 在 embr 缓冲区内输入新的网址或搜索词 | 自定义配置/embr |
| `C-c C-c` | 打开 embr 的命令菜单 | 自定义配置/embr |
| `C-c C-c o` | 同 `C-c C-l`，从命令菜单进入 | embr |
| `C-c C-c ?` | 列出全部浏览器键位 | embr |

`M-x embr-browse` 本身不接受网址，只会打开 `embr-home-url`；`C-c b b`
是把它和 `embr-navigate` 串起来的封装，加前缀参数（`C-u C-c b b`）则
只切回浏览器不提示。

`URL/Search:` 提示符接受两种输入：像网址的（`example.com`、
`https://…`）直接访问，其余当作搜索词交给 DuckDuckGo。提示符带历史
补全，上下键可翻已访问过的地址；`C-u C-c C-l` 清空这份历史。

embr 默认把命令菜单放在 `C-c`、把输入网址放在 `C-l`。本配置把菜单移到
`C-c C-c`、输入网址移到 `C-c C-l`，好让 `C-l` 保持 Emacs 原本的
`recenter-top-bottom`。一个键不能既是命令又是前缀，所以这两处必须一起
改；菜单键由 `embr-dispatch-key` 控制。

在 embr 缓冲区内，其余按键基本都转发给网页，全局键位不再生效；`C-x`、
`M-x` 保留给 Emacs。鼠标左键点击顶部的地址栏，会复制当前网址并直接进入
`URL/Search:` 提示符。缓冲区外任意位置的网址也可以直接点击打开
（`goto-address`），Org、帮助、编译输出和 Overleaf 项目链接默认使用系统浏览器。

配置使用开源的 Playwright Chromium 引擎。**每台机器都要各跑一次**
`M-x my-browser-setup`：它用 uv 在 `~/.local/share/embr/.venv` 建立
Python 环境并下载浏览器，都在仓库之外。前提是装好 uv，除此之外不依赖
系统上任何一个 python3——uv 会自己下载对应版本的 CPython，macOS 和
Linux 因此用的是同一个解释器。重复执行即更新。

显示模式按机器自动判断：装了 Xvfb 的 Linux 用 `headed-offscreen`，
macOS 和没有 Xvfb 的机器用无头模式。无头模式下网页没有滚动条，也装不了
uBlock Origin 之类的扩展——它们都要先在有界面的浏览器里启用一次。两种
模式下都可用的广告拦截是域名黑名单：`M-x embr-install-or-update-blocklist`，
它与引擎无关，用 `M-x embr-remove-blocklist` 移除。

## 原全局快捷键

| 快捷键 | 命令 | 说明 |
| --- | --- | --- |
| `C-c b ?` | `embr-info` | 查看 embr 的安装诊断信息 |
| `C-c b b` | `my-browser-open` | 打开 embr 浏览器并提示输入网址 |
| `C-c b i` | `embr-browse-incognito` | 用隐身会话打开网址 |

## 浏览器内部键位

| 快捷键 | 命令 | 说明 |
| --- | --- | --- |
| `!` | `embr-self-insert` | 把按键转发给浏览器 |
| `"` | `embr-self-insert` | 把按键转发给浏览器 |
| `#` | `embr-self-insert` | 把按键转发给浏览器 |
| `$` | `embr-self-insert` | 把按键转发给浏览器 |
| `%` | `embr-self-insert` | 把按键转发给浏览器 |
| `&` | `embr-play-external` | 用外部程序打开当前页面地址 |
| `'` | `embr-self-insert` | 把按键转发给浏览器 |
| `(` | `embr-self-insert` | 把按键转发给浏览器 |
| `)` | `embr-self-insert` | 把按键转发给浏览器 |
| `*` | `embr-self-insert` | 把按键转发给浏览器 |
| `+` | `embr-self-insert` | 把按键转发给浏览器 |
| `,` | `embr-self-insert` | 把按键转发给浏览器 |
| `-` | `embr-self-insert` | 把按键转发给浏览器 |
| `.` | `embr-self-insert` | 把按键转发给浏览器 |
| `/` | `embr-self-insert` | 把按键转发给浏览器 |
| `0` | `embr-self-insert` | 把按键转发给浏览器 |
| `1` | `embr-self-insert` | 把按键转发给浏览器 |
| `2` | `embr-self-insert` | 把按键转发给浏览器 |
| `3` | `embr-self-insert` | 把按键转发给浏览器 |
| `4` | `embr-self-insert` | 把按键转发给浏览器 |
| `5` | `embr-self-insert` | 把按键转发给浏览器 |
| `6` | `embr-self-insert` | 把按键转发给浏览器 |
| `7` | `embr-self-insert` | 把按键转发给浏览器 |
| `8` | `embr-self-insert` | 把按键转发给浏览器 |
| `9` | `embr-self-insert` | 把按键转发给浏览器 |
| `:` | `embr-self-insert` | 把按键转发给浏览器 |
| `;` | `embr-self-insert` | 把按键转发给浏览器 |
| `<` | `embr-self-insert` | 把按键转发给浏览器 |
| `<backspace>` | `embr-self-insert` | 把按键转发给浏览器 |
| `<backtab>` | `embr-self-insert` | 把按键转发给浏览器 |
| `<delete>` | `embr-self-insert` | 把按键转发给浏览器 |
| `<down>` | `embr-self-insert` | 把按键转发给浏览器 |
| `<end>` | `embr-self-insert` | 把按键转发给浏览器 |
| `<escape>` | `embr-self-insert` | 把按键转发给浏览器 |
| `<f5>` | `embr-refresh` | 刷新当前页面 |
| `<home>` | `embr-self-insert` | 把按键转发给浏览器 |
| `<left>` | `embr-self-insert` | 把按键转发给浏览器 |
| `<next>` | `embr-self-insert` | 把按键转发给浏览器 |
| `<prior>` | `embr-self-insert` | 把按键转发给浏览器 |
| `<return>` | `embr-self-insert` | 把按键转发给浏览器 |
| `<right>` | `embr-self-insert` | 把按键转发给浏览器 |
| `<tab>` | `embr-self-insert` | 把按键转发给浏览器 |
| `<up>` | `embr-self-insert` | 把按键转发给浏览器 |
| `=` | `embr-self-insert` | 把按键转发给浏览器 |
| `>` | `embr-self-insert` | 把按键转发给浏览器 |
| `?` | `embr-self-insert` | 把按键转发给浏览器 |
| `@` | `embr-self-insert` | 把按键转发给浏览器 |
| `[` | `embr-self-insert` | 把按键转发给浏览器 |
| `\` | `embr-self-insert` | 把按键转发给浏览器 |
| `]` | `embr-self-insert` | 把按键转发给浏览器 |
| `^` | `embr-self-insert` | 把按键转发给浏览器 |
| `_` | `embr-self-insert` | 把按键转发给浏览器 |
| ``` | `embr-self-insert` | 把按键转发给浏览器 |
| `A` | `embr-self-insert` | 把按键转发给浏览器 |
| `a` | `embr-self-insert` | 把按键转发给浏览器 |
| `B` | `embr-self-insert` | 把按键转发给浏览器 |
| `b` | `embr-self-insert` | 把按键转发给浏览器 |
| `C` | `embr-self-insert` | 把按键转发给浏览器 |
| `c` | `embr-self-insert` | 把按键转发给浏览器 |
| `C--` | `embr-zoom-out` | 页面缩小 |
| `C-0` | `embr-zoom-reset` | 页面缩放恢复 100% |
| `C-=` | `embr-zoom-in` | 页面放大 |
| `C-a` | `embr-self-insert` | 把按键转发给浏览器 |
| `C-b` | `embr-self-insert` | 把按键转发给浏览器 |
| `C-d` | `embr-self-insert` | 把按键转发给浏览器 |
| `C-e` | `embr-self-insert` | 把按键转发给浏览器 |
| `C-f` | `embr-self-insert` | 把按键转发给浏览器 |
| `C-n` | `embr-self-insert` | 把按键转发给浏览器 |
| `C-p` | `embr-self-insert` | 把按键转发给浏览器 |
| `C-r` | `embr-isearch-backward` | 在页面中反向搜索 |
| `C-s` | `embr-isearch-forward` | 在页面中正向搜索 |
| `C-v` | `embr-self-insert` | 把按键转发给浏览器 |
| `C-y` | `embr-paste` | 把剪切环内容粘贴到浏览器 |
| `D` | `embr-self-insert` | 把按键转发给浏览器 |
| `d` | `embr-self-insert` | 把按键转发给浏览器 |
| `E` | `embr-self-insert` | 把按键转发给浏览器 |
| `e` | `embr-self-insert` | 把按键转发给浏览器 |
| `F` | `embr-self-insert` | 把按键转发给浏览器 |
| `f` | `embr-self-insert` | 把按键转发给浏览器 |
| `G` | `embr-self-insert` | 把按键转发给浏览器 |
| `g` | `embr-self-insert` | 把按键转发给浏览器 |
| `H` | `embr-self-insert` | 把按键转发给浏览器 |
| `h` | `embr-self-insert` | 把按键转发给浏览器 |
| `I` | `embr-self-insert` | 把按键转发给浏览器 |
| `i` | `embr-self-insert` | 把按键转发给浏览器 |
| `J` | `embr-self-insert` | 把按键转发给浏览器 |
| `j` | `embr-self-insert` | 把按键转发给浏览器 |
| `K` | `embr-self-insert` | 把按键转发给浏览器 |
| `k` | `embr-self-insert` | 把按键转发给浏览器 |
| `L` | `embr-self-insert` | 把按键转发给浏览器 |
| `l` | `embr-self-insert` | 把按键转发给浏览器 |
| `M` | `embr-self-insert` | 把按键转发给浏览器 |
| `m` | `embr-self-insert` | 把按键转发给浏览器 |
| `M-<` | `embr-self-insert` | 把按键转发给浏览器 |
| `M->` | `embr-self-insert` | 把按键转发给浏览器 |
| `M-b` | `embr-self-insert` | 把按键转发给浏览器 |
| `M-f` | `embr-self-insert` | 把按键转发给浏览器 |
| `M-v` | `embr-self-insert` | 把按键转发给浏览器 |
| `M-w` | `embr-copy` | 把浏览器中选中的内容复制到剪切环 |
| `N` | `embr-self-insert` | 把按键转发给浏览器 |
| `n` | `embr-self-insert` | 把按键转发给浏览器 |
| `O` | `embr-self-insert` | 把按键转发给浏览器 |
| `o` | `embr-self-insert` | 把按键转发给浏览器 |
| `P` | `embr-self-insert` | 把按键转发给浏览器 |
| `p` | `embr-self-insert` | 把按键转发给浏览器 |
| `Q` | `embr-self-insert` | 把按键转发给浏览器 |
| `q` | `embr-self-insert` | 把按键转发给浏览器 |
| `R` | `embr-self-insert` | 把按键转发给浏览器 |
| `r` | `embr-self-insert` | 把按键转发给浏览器 |
| `S` | `embr-self-insert` | 把按键转发给浏览器 |
| `s` | `embr-self-insert` | 把按键转发给浏览器 |
| `SPC` | `embr-self-insert` | 把按键转发给浏览器 |
| `T` | `embr-self-insert` | 把按键转发给浏览器 |
| `t` | `embr-self-insert` | 把按键转发给浏览器 |
| `U` | `embr-self-insert` | 把按键转发给浏览器 |
| `u` | `embr-self-insert` | 把按键转发给浏览器 |
| `V` | `embr-self-insert` | 把按键转发给浏览器 |
| `v` | `embr-self-insert` | 把按键转发给浏览器 |
| `W` | `embr-self-insert` | 把按键转发给浏览器 |
| `w` | `embr-self-insert` | 把按键转发给浏览器 |
| `X` | `embr-self-insert` | 把按键转发给浏览器 |
| `x` | `embr-self-insert` | 把按键转发给浏览器 |
| `Y` | `embr-self-insert` | 把按键转发给浏览器 |
| `y` | `embr-self-insert` | 把按键转发给浏览器 |
| `Z` | `embr-self-insert` | 把按键转发给浏览器 |
| `z` | `embr-self-insert` | 把按键转发给浏览器 |
| `{` | `embr-self-insert` | 把按键转发给浏览器 |
| `|` | `embr-self-insert` | 把按键转发给浏览器 |
| `}` | `embr-self-insert` | 把按键转发给浏览器 |
| `~` | `embr-self-insert` | 把按键转发给浏览器 |
| `C-c C-c` | `embr-dispatch` | 打开浏览器命令菜单 |
| `C-c C-l` | `embr-navigate` | 打开网址，非网址则作为搜索词 |
