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
| 左、右摇杆 | 移动鼠标，偏转越大越快 |
| A 或按下左摇杆 | 鼠标左键，按住并移动可拖拽 |
| B / X / Y | ⌘[ 后退 / 空格 / 鼠标右键 |
| LB / RB | 方向键 ← / → |
| LT / RT | 向上 / 向下滚轮，压得越深越快 |
| 十字键上下 | 调高 / 调低系统音量 |
| 十字键左右 | ⌘⇧[ / ⌘⇧]，在支持的应用里切换标签页 |
| 按下右摇杆 | ⌘W，关闭当前标签页或窗口 |
| View / Menu 单独松开 | Esc / ⌘空格 |
| View + Menu | 暂停或恢复，组合键不会额外发送 Esc 和 ⌘空格 |
| Share 和 Xbox 徽标 | 默认交给系统，缺少 Share 不影响其他按键 |

## 自定义

菜单栏选「编辑按键映射…」，修改 `~/Software/config/gamepad/mapping.json`，保存后点「重新载入映射」。
保留[默认文件](../components/gamepad/mapping.json)的所有键名，只修改值。例如将 `"RSB": "cmd+w"`
改为 `"RSB": "none"` 即可避免误关窗口。摇杆移动、暂停组合键固定。支持以下动作。

- 鼠标和音量可用 `click`、`rightclick`、`scroll-up`、`scroll-down`、`volume-up`、`volume-down`。
- 普通键可用 `left`、`right`、`up`、`down`、`pageup`、`pagedown`、`space`、`escape`、`enter`、`tab`、`backspace`、`delete`。
- 快捷键可用 `cmd+[`、`cmd+]`、`cmd+shift+[`、`cmd+shift+]`、`cmd+space`、`cmd+w`、`cmd+t`、`cmd+f`、`cmd+r`、`cmd+shift+3`。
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
