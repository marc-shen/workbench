# Xbox 手柄遥控 Mac

Workbench Gamepad 是 macOS 12 及以上的菜单栏应用。按键布局参考
[xbox-mac-ctrl](https://github.com/joeseesun/xbox-mac-ctrl)，
使用系统的 GameController 和 CoreGraphics 框架独立实现。
Workbench 通过 Apple Command Line Tools 在本机编译并签名，无需 sudo、额外 Python 包或联网下载。

## 第一次使用

已安装 WB 菜单栏时，可通过「WB → 权限与后台管理…」或 `wb permissions setup` 按提示设置。
检测时无需连接手柄。可以用 `wb permissions check` 复核实际的键鼠事件权限。
单独使用手柄应用时按以下步骤操作。

1. 在 macOS 蓝牙设置中连接手柄，或用支持数据传输的 USB 线连接。
2. 运行 `workbench gamepad install` 和 `workbench gamepad start`。整机安装已包含第一步。
3. 通过「WB → Xbox 手柄 → 打开手柄控制菜单 → 打开授权菜单…」或独立手柄图标选择「授权辅助功能…」。在「系统设置 → 隐私与安全性 → 辅助功能」中打开 **Workbench Gamepad**。如果列表中没有它，点击「+」，按 ⌘⇧G 输入 `~/Software/apps/gamepad/current/`，选中 `Workbench Gamepad.app`。自定义安装目录可通过 `workbench gamepad list` 查看。
4. 运行 `workbench gamepad status`。显示「等待 Xbox 手柄」表示权限已生效，当前没有检测到手柄。显示「遥控中」后先松开所有按钮、摇杆和扳机，再推动摇杆。未授权时不会发送键鼠事件。

同一安装目录的 WB 菜单栏运行时，手柄会收起单独的图标。退出 WB 后图标自动恢复，手柄仍可使用。
两个应用各自保留登录启动选项。

把指针停在「打开手柄控制菜单」即可展开第三级菜单。悬停不会改变手柄状态。
从 WB 选择暂停、恢复或重新载入映射时，WB 会短暂重启手柄应用以读取设置，保留原签名和授权。
也可用 `wb gamepad pause`、`wb gamepad resume` 和 `wb gamepad edit` 操作。用手柄的 **View + Menu** 切换暂停时不重启。

一次控制一只 macOS 识别为 Xbox 的手柄。断开后会等待重连或接管下一只可用的 Xbox 手柄。
当前应用即使在后台也会接收输入，快捷键作用于前台窗口。玩游戏前请按 **View + Menu** 暂停，
也可点菜单栏「暂停遥控」。再次按组合键或点菜单可恢复。应用记住暂停状态。

## 保留辅助功能授权

首次授权后，`wb gamepad install` 和 `wb gamepad upgrade` 会验证并保留已安装的应用。
日常升级和旧版 `--all` 跳过手柄应用。全量升级 `wb system upgrade all` 校验并保留已授权版本。WB 菜单栏和管理脚本可独立更新，修改映射也无需重新签名。
因此即使 `wb gamepad update` 提示有新的原生版本，沿用已授权版本也可以正常使用。

如果刚刚授权，键鼠事件检查可能仍沿用旧结果。WB 菜单栏会复查当前用户同一安装目录的手柄进程。
连续两次检测到辅助功能已开启而键鼠事件仍未通过时，WB 会在几秒内尝试重启一次手柄应用。
如果检查仍未通过，WB 会停止重试。不会修改系统隐私设置，也不会启动已经退出的手柄应用。
单独使用旧版手柄应用、没有运行 WB 菜单栏时，可执行 `wb gamepad restart` 刷新。

只有需要更新原生手柄代码时才执行 `wb gamepad upgrade --rebuild`，然后重启手柄应用。
本机临时签名可能随编译结果变化。替换程序、撤销授权或重置系统隐私设置后，macOS 可能要求再次授权。

## 已授权但光标不动

如果系统设置中已打开 **Workbench Gamepad** 的辅助功能，先退出并重新打开应用。
若仍显示「需要辅助功能权限」或「辅助功能已开启，键鼠事件仍被拒绝」，
macOS 可能保留了旧版单独请求发送键鼠事件时的拒绝记录。
可以在终端中仅重置这个应用的 `PostEvent` 记录，保留辅助功能授权和登录启动设置。

```sh
workbench gamepad stop
/usr/bin/tccutil reset PostEvent org.workbench.gamepad
workbench gamepad start
workbench gamepad status
```

看到「遥控中」后松开所有按键和扳机，让摇杆回中，再推动摇杆。显示「已暂停」时按 View + Menu 恢复。

## 默认操作

| 按键 | 操作 |
| --- | --- |
| 十字键 | 上、下、左、右方向键。启动台中由 macOS 直接处理，WB 不重复发送方向键 |
| 左摇杆 | 全向滚动，支持上下、左右和斜向，轻推慢滚，推到底快速滚动 |
| 右摇杆 | 全向移动指针，轻推微调，偏转越大越快 |
| LB / RB（L1 / R1） | 向上 / 向下翻页（Page Up / Page Down），每按一次翻一页 |
| RT / LT（R2 / L2） | 鼠标左键（按住拖拽）/ 右击一次 |
| 按下左 / 右摇杆 | 右击 / 左击 |
| 按住 X，再按下左摇杆（L3） | 在慢速和快速两档之间切换右摇杆指针速度 |
| A / B | 回车 / Esc |
| 按住 X，点按 L1 / R1 | 复制（⌘C）/ 粘贴（⌘V） |
| 按住 X，点按 Select | 松开 Select 时关闭当前标签页（⌘W），部分应用会关闭窗口 |
| 按住 Y，再按住 Select 满 1 秒 | 退出当前应用（⌘Q），只触发一次，提前松开任一键取消 |
| 按住 X ＋ 十字键 ↑ ↓ ← → | 音量加、音量减、上一曲、下一曲 |
| 按住 Y ＋ 十字键 ↑ ↓ ← → | 亮度加、亮度减、暂停、继续播放 |
| 按住 X ＋ Y ＋ 十字键 ↑ / ↓ | 上一个 / 下一个标签页（⌘⇧[ / ⌘⇧]） |
| 按住 X ＋ Y ＋ 十字键 ← / → | 网页后退 / 前进（⌘[ / ⌘]） |
| View（Select） | 短按 ⌘Tab 快速切换，按住约 0.12 秒显示应用切换器，用十字键左右选择，松开确认 |
| Menu（Start） | ⌘空格 |
| 按住 X，点按 Menu（Start） | 打开 macOS 虚拟键盘，进入后用 B 收起 |
| View + Menu | 暂停或恢复手柄，不触发单键快捷键 |
| Xbox 徽标（Home） | 短按打开或收起完整启动台，按住 0.5 秒切换应用，十字键左右选择，松开确认 |
| Share | 默认交给系统 |

在 macOS 15 上，使用 Home 快捷键前，在「系统设置 → 游戏控制器」关闭「按下主屏幕按钮打开启动台」。
这个系统开关影响所有手柄。关闭后，WB 在正常遥控模式下接管 Xbox Home，长按通过 ⌘Tab 切换应用。
暂停遥控、退出 WB 或打开虚拟键盘时，WB 不处理 Home。重新打开系统开关即可恢复系统的游戏分类和长按操作。
如果系统没有安装启动台，WB 不接管 Home。

在「预览」中双击选词时，把指针停在可选文字上，快速按两次 RT（R2）或按下两次右摇杆（R3）。
每次都要松开。连击间隔跟随 macOS 的双击速度设置，移动超过 4 个屏幕坐标单位、滚动或右击会中断连击。

X + Start 通过 macOS 菜单栏的输入法菜单切换虚拟键盘，沿用手柄应用的辅助功能权限。
如果提示「请启用输入法菜单」，请在「系统设置 → 键盘 → 文本输入 → 编辑」中打开「在菜单栏中显示输入法菜单」。
先点入文本框，再按 X + Start。出现蓝色选框后，松开按键并让摇杆回中，进入独立键盘模式。

| 虚拟键盘打开时 | 操作 |
| --- | --- |
| 左摇杆或十字键 | 上下左右选键，持续推住或长按会连续移动。按下 L3 时暂停摇杆选键 |
| A | 输入选中的键 |
| B | 收起虚拟键盘，恢复桌面模式 |
| X / Y | 立即退格 / 空格。长按 X 约 0.4 秒后连续删除 |
| L3（按下左摇杆） | 切换大写锁定 |
| L2（左扳机） | 按住 Shift，松开释放 |
| L1 / R1 | 请求鼠须管切到中文 / 英文 |
| Start / Select | 回车 / 切换已启用的输入法 |
| 右摇杆和 R2 | 移动指针和鼠标左击 |

进入键盘模式时，如果当前输入法是鼠须管，手柄会请求一次中文模式。
如果当前是 ABC，先用 Select 切到鼠须管，再按 L1。输入拼音后按 Y 确认首选词。
中英文切换依赖鼠须管支持模式通知；不支持时可按输入法配置轻点 L2（Shift）切换。

键盘模式下暂停左摇杆滚动、桌面的 X / Y 组合键、肩键翻页和应用切换。
**请用 B 收起键盘**，此时 X 和 Start 分别执行退格与回车。
退出时松开按键，让摇杆回中，避免同一次按键触发桌面操作。Select + Start 仍用于暂停和恢复。

选框根据系统虚拟键盘的辅助功能信息定位，
不覆盖关闭、最小化和选项按钮。如果更换布局后没有出现选框，可用右摇杆和 RT 直接点击。

桌面模式下 X、Y 单按没有动作。先按住功能键，再按方向，松开方向键后可以继续组合。
亮度调节需要显示器支持系统亮度键。暂停和继续分别调用 macOS 的私有 MediaRemote 接口，
取决于系统版本和当前播放器支持。横向滚动需要应用有可横向滚动的内容。两个摇杆可同时使用，各自按偏转角度和幅度连续响应。

已有安装会保留原映射。要从旧程序迁移，先备份自己的映射，使用 `wb gamepad upgrade --rebuild`
升级原生程序，再复制[新默认映射](../components/gamepad/mapping.json)到 `~/Software/config/gamepad/mapping.json`，
执行 `wb gamepad check` 和 `wb gamepad restart`。重新编译后可能需要在辅助功能中重新授权。

## Steam Deck 风格桌面布局（兼容已有签名）

[桌面预设](../components/gamepad/desktop.json)参考 [Steam Deck 桌面操作](https://www.deckguy.eu/steam-deck-buttons-in-desktop-mode-how-to-navigate-desktop-mode-in-steam-deck/)，
适配已有 Xbox 手柄应用。备份当前映射后，将预设内容复制到 `~/Software/config/gamepad/mapping.json`，
执行 `wb gamepad check` 和 `wb gamepad restart`，无需重新编译。

| 按键 | 操作 |
| --- | --- |
| 右摇杆或左摇杆 | 移动指针 |
| RB 或按下右摇杆 | 左击，按住可拖拽 |
| LB 或按下左摇杆 | 右击 |
| LT / RT | 向上 / 向下滚动，随按压深度加速 |
| 十字键 | 四个方向键 |
| A / B / X / Y | 回车 / Esc / 空格 / Tab |
| View / Menu | ⌘[ 后退 / ⌘空格聚焦搜索 |
| View + Menu | 暂停或恢复 |

该预设兼容旧版扳机连发逻辑，用肩键负责点击，保留扳机滚动。X 发送空格，不调出屏幕键盘。

## 自定义

菜单栏选「编辑按键映射…」，修改 `~/Software/config/gamepad/mapping.json`，保存后点「重新载入映射」。
默认使用快速档。按住 X 点按 L3，每次按下切换一次，屏幕会短暂显示档位。松开 L3 后可再按一次切回。
单按 L3 仍为右击。应用会记住上次选择，可用 `wb gamepad status` 查看当前档位。
两档均保留 15% 圆形死区。慢速档固定使用 1 倍线性响应，快速档使用映射文件中的参数。

快速档的 `PointerSpeed` 设置指针速度倍率，取值 0.5 到 3，默认配置为 2.5。`PointerPower` 设置曲线指数，
取值 1 到 3，默认配置为 1.5。中心 15% 为圆形死区。满推在每秒 60 帧时约移动 1800 个屏幕坐标单位。
提高指数可降低中小幅度的速度，满推速度保持不变。两项均不影响滚动。将两项都设为 1 可恢复原来的线性响应。

触及屏幕外缘后，指针停在屏幕内并继续发送摇杆的位移。要在全屏应用中唤出菜单栏，
将右摇杆向上推到屏幕顶部并稍作停留。相邻屏幕之间仍允许移动指针。

修改速度或曲线后重新载入映射即可，无需重新签名。

保留[默认文件](../components/gamepad/mapping.json)的按钮键名。`LeftStick` 默认设为 `scroll` 启用全向滚动，设为 `pages` 恢复旧版四向翻页，
设为 `mouse` 或省略此项则双摇杆均移动鼠标。`X` 专用值 `media` 和 `Y` 专用值 `display` 启用对应组合键。
将功能键设为其他普通动作会关闭该组组合键。暂停组合键固定。

- 鼠标和音量可用 `click`、`rightclick`、`scroll-up`、`scroll-down`、`volume-up`、`volume-down`。
- 普通键可用 `left`、`right`、`up`、`down`、`pageup`、`pagedown`、`space`、`escape`、`enter`、`tab`、`backspace`、`delete`。
- 快捷键可用 `cmd+tab`、`cmd+[`、`cmd+]`、`cmd+shift+[`、`cmd+shift+]`、`cmd+space`、`cmd+w`、`cmd+q`、`cmd+c`、`cmd+v`、`cmd+t`、`cmd+f`、`cmd+r`、`cmd+shift+3`。
- `none` 关闭这一项映射。系统保留的手柄操作仍可能触发。

如果映射无效，重新载入会停止输出。修正后可先运行 `workbench gamepad check`，再重新载入。
安装和升级均保留已有的映射文件。

## 管理

```sh
workbench gamepad list     # 查看路径及登录启动设置
workbench gamepad status   # 查看运行状态、手柄和 Share 键
workbench gamepad check    # 校验应用签名与映射，无需手柄或授权
workbench gamepad stop     # 退出应用，不影响登录启动设置
workbench gamepad start    # 打开应用，重复执行不会创建第二个实例
workbench gamepad open     # 再次打开正在运行的应用，显示手柄控制菜单
workbench gamepad restart  # 只重启手柄应用
workbench gamepad enable   # 从下次登录自动打开
workbench gamepad disable  # 取消登录启动，保留当前运行状态
workbench gamepad update   # 比较已安装版本与当前 Workbench 源码
workbench gamepad upgrade  # 保留已授权版本，缺失时安装
```

登录启动仅使用当前用户的 `~/Library/LaunchAgents/org.workbench.gamepad.plist`，
退出后不会自动拉起。停用时执行 `disable` 和 `stop`。长期不再使用时可在系统设置中撤销该应用的辅助功能权限。
