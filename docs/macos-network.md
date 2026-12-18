# macOS 网络客户端

Mac 使用与 Steam Deck 相同固定版本的 Mihomo 核心和 MetaCubeXD 网页。macOS 使用
LaunchDaemon 管理 TUN 后台；Steam Deck 的 systemd、NetworkManager 和休眠监督器不会复制到 Mac。
Tailscale 按用途选择安装方式：个人使用默认从官网下载稳定版 PKG 图形客户端；服务器使用
Homebrew 的 `tailscale` formula，通过 `sudo brew services` 安装 root 级 `tailscaled` LaunchDaemon，
开机即运行。图形版需要用户登录，适合日常电脑及使用其他设备的出口节点。

## 部署与入口

```sh
workbench mihomo install
workbench mihomo apply
workbench mihomo open
workbench tailscale install # 新机在终端选择用途，回车默认个人使用
workbench tailscale apply   # 图形版打开应用授权；服务器版在终端显示登录链接
workbench tailscale check
```

也可直接指定用途（仅 macOS）：

```sh
wb tailscale install --mode=personal  # 官网图形版
wb tailscale install --mode=server    # tailscaled 系统服务
```

新机非交互安装默认 `personal`。已有安装会自动识别并保留原模式，包括停止运行的 Homebrew 服务；
成功安装后记录到 `~/Software/config/tailscale/macos-mode.json`。后续 install/upgrade/apply、
start/stop/restart、show/set 以及 Mihomo 页面转发都使用所选版本，不会自动迁移或并行运行两个版本。
`--mode` 只用于 install，Tab 补全也提供两个选项。

图形版安装包取自 `pkgs.tailscale.com`，安装前验证官网 SHA256、PKG 签名和 Gatekeeper。
`update` 检查最新稳定版，已有相同或更高版本不会降级；App Store 版或用户目录中的应用不会被覆盖。
图形版安装完成后运行 `wb tailscale apply`，在应用中批准系统扩展、VPN 并登录，再运行一次
`wb tailscale apply` 初始化默认设置。授权未完成时明确显示待完成，不标记默认设置成功。
图形版 `open` 打开应用，`stop` 断开 VPN，`start` 连接，`restart` 断开后重新连接；
这些连接操作和 `set` 使用当前用户的应用内 CLI，不要求 sudo。图形版日志来自 macOS 统一日志。

完整新机部署使用 `./install.sh macos` 或 `workbench system install macos`；Mac 上省略 profile
也默认选择 macos。`workbench profile apply --only network` 准备两个客户端，系统授权另用 apply。
安装使用终端 sudo 授权；整机安装/更新开始时验证一次，在任务期间每 45 秒续期，结束后停止续期。
密码由 sudo 直接读取，不保存到文件、日志或环境变量，不创建永久免密规则。
Tailscale 登录仍需浏览器授权，Apple Command Line Tools 首次安装仍可能需要系统交互；
个人图形版的系统扩展/VPN 授权必须在 macOS 界面完成，服务器版无需此步骤。
网页切换节点、规则模式和 TUN 无需再次授权。非交互后台任务不弹密码框，缺少授权时明确失败。
Finder 的 `~/Applications/Mihomo.app` 打开同一网页。

首次安装会在本机导入 Clash Verge Rev 当前订阅、前置自定义规则、自定义策略组和已保存的选择。
不支持自动迁移删除/重排订阅规则的修改，遇到这种配置会明确停止。原应用和配置保留；apply
成功后停用其登录项和系统 helper，避免两个 TUN 接管网络。不会卸载 Clash Verge。
新机无需提前提供订阅。install/apply 会安装核心、网页、系统服务和每日更新任务，创建权限 600 的
`~/Software/config/mihomo/subscription.url`。未配置订阅时页面可用，使用 DIRECT 模式，关闭 TUN 和 DNS 接管。
填入订阅后运行 `wb mihomo upgrade subscription`；首次有效订阅通过验证和热加载后启用规则模式及 TUN。

更新入口按对象分开：

```sh
wb mihomo upgrade subscription  # 下载订阅、合并本机覆盖、验证并热加载
wb mihomo upgrade core          # 校验并更新 Mihomo 内核，运行中的服务会重启
wb mihomo upgrade ui            # 更新 MetaCubeXD，保留 DNS 显示兼容层；刷新网页生效
```

不带目标的 `wb mihomo upgrade` 只显示用法，不执行更新。每日任务显式调用 `upgrade subscription`。
内核和界面按 `components/mihomo/component.toml` 固定版本与 SHA256 更新，不自动追踪上游 latest。
界面在独立目录完成解包、兼容性检查后切换，不拉取订阅或重启内核；不兼容时保留旧界面。
网页内的“更新控制面板”会提示执行 `wb mihomo upgrade ui`，避免内核直接下载上游界面覆盖 DNS 兼容补丁。
如果更新前端后又显示 `fake-ip`、DNS 列表为空或页面资源损坏，运行 `wb mihomo fix`。
命令对照经过 SHA256 校验的仓库固定版本检查完整网页和已保存配置的 DNS 快照，自动恢复兼容层及更新保护。
修复候选在独立目录验证，成功后才切换；旧目录保留，文件不可读时也无需修改 root 所有的旧文件。
每次修复生成新的浏览器缓存标记，健康界面仅更新此标记；随后刷新页面，必要时按 `⌘⇧R`。
命令不需要管理员权限，不更新订阅或内核，不改变节点选择、DNS 设置及运行状态；它修复网页显示，不处理所有网络故障。
已有校验通过的下载缓存时可离线修复，否则会下载固定版本；下载或校验失败时保留当前界面。
内核先用当前配置验证，更新系统内核可能需要管理员权限；失败时恢复旧版本。
服务原本停止时仅准备内核，需另行运行 `wb mihomo apply` 安装系统副本并启用。
已经配置订阅的设备继续保留网页上主动选择的 mode/TUN 状态。
文件每行一个 URL，忽略空行、整行 `#` 注释和重复 URL。
已有配置的服务故障、订阅格式错误、下载和验证失败仍会报错，不会当作“未提供订阅”忽略。

```text
# 第一个订阅提供主规则、策略组和节点
https://example.com/main-clash-subscription
# 后续完整订阅同时导入节点、策略组和规则
https://example.net/extra-clash-subscription
```

第一个必须是包含 `proxies`、`proxy-groups` 和 `rules` 的完整 Clash YAML；后续订阅可以是
完整 Clash YAML 或仅含 `proxies` 的节点 YAML。暂不转换 Base64/分享链接列表。
保存后运行 `workbench mihomo upgrade subscription`，会一次性拉取所有源、验证并热加载。任一源失败时，
整套旧配置保留。不要直接编辑生成的 `config.yaml`。

每个源生成一个 Mihomo **本地文件代理提供者**，后台统一管理远程更新。原主订阅的策略组
继续保持其节点范围和默认顺序；可在主选择组选择 `📚 全部订阅`，再选 `📦 订阅 1 / 2 / …`。
额外订阅的节点带源标识前缀，避免同名冲突；自动回退组不会扩大到额外订阅。
删除一行后更新即可移除该源。规则优先级为：内置 Tailscale/局域网等保护 → 本机
`overrides.yaml` 的 `prepend-rules` → 按 URL 顺序排列的订阅规则 → 第一订阅的 MATCH。
同一目标命中多个来源时，前面的规则优先；后续订阅的 MATCH 不导入。
额外来源的策略组也加源前缀，不会误用主订阅的同名组。

规则按原顺序的连续同策略段生成 inline 规则提供者，网页可查看；一个订阅可对应多个
规则提供者。`workbench-global-override-*` 是全局覆盖，`workbench-subscription-*`
是订阅规则。修改本机覆盖后运行 `workbench mihomo upgrade subscription`，不要编辑生成的 config.yaml。
额外来源的原生 inline/HTTP 规则提供者会保留并隔离命名；HTTP 提供者仍由核心独立更新。
额外来源若引用本地规则文件、动态代理提供者或 sub-rules，会明确拒绝自动合并，保留旧配置。

网页可查看、测速及重新载入本地代理提供者；这些提供者的“更新”按钮不会下载远程订阅。
生成的 inline 规则提供者随主配置更新，没有独立远程更新任务。
远程更新使用 `workbench mihomo upgrade subscription` 或每日任务，保证节点、组和规则使用同一批快照。
快照在 `config/mihomo/subscriptions/`，本机源缓存为 `subscriptions.json`；均为私密数据，
不进入 Git。Mac 保留当前和前一批提供者文件，便于配置加载失败时恢复。

| 操作 | Mihomo | Tailscale |
| --- | --- | --- |
| `install` | 安装核心、网页，准备配置和每日更新任务 | 按模式安装官网图形版或 formula 系统服务 |
| `apply` | 安装并启动系统后台，需要管理员授权 | 图形版打开应用授权；服务器版启动服务并显示首次登录链接 |
| `update` | 比较订阅内容或固定版本，保持现有配置 | 检查所选版本 |
| `upgrade` | 更新订阅，验证后通过 API 热加载，失败保留/恢复旧配置 | 更新已选版本；服务器版升级后重启服务 |
| `start / stop / restart` | 控制 LaunchDaemon，需要管理员授权 | 图形版连接/断开 VPN；服务器版控制 LaunchDaemon，保留身份 |
| `status / check` | 查看核心、TUN、网页及定时任务 | 检查客户端状态；图形版还检查 exit-node 与 TUN 冲突 |
| `open / logs` | 打开网页 / 读取核心日志 | 图形版打开应用/统一日志；服务器版管理网页/tailscaled.log |
| `show / set` | — | 查看或修改 DNS、子网路由、提供出口、使用出口节点 |

`wb mihomo upgrade` 需要指定 `subscription`、`core` 或 `ui`。内核和网页版本由组件 TOML 固定。Tailscale 已安装时 install 不重复安装；DNS/出口默认值仅首次初始化，之后保留用户选择；显式 upgrade
才更新。已加载 daemon 的 `Stopped` 表示用户主动断开，check 不会擅自连接；
服务器版 `wb tailscale stop` 停止系统服务，check 会提示未加载；图形版仅断开 VPN。
start/restart 不重置网络偏好。

## Tailscale DNS 与出口设置

macOS 和 Steam Deck 共用这些命令，参数已加入 Tab 补全。默认值分别为：

| 选项 | 含义 | 默认 |
| --- | --- | --- |
| `--accept-dns` | 接受 Tailnet 下发的 DNS 配置 | `false` |
| `--advertise-exit-node` | 让本机向其他设备提供互联网出口 | `false` |
| `--exit-node` | 使用指定设备作为本机出口 | `false`，即不使用 |
| `--accept-routes` | 接受其他设备发布的子网路由 | 保留客户端当前值，不由 Workbench 初始化 |

```sh
wb tailscale show                         # 读取 daemon 实际设置，不修改配置
wb tailscale set --accept-dns=false
wb tailscale set --accept-dns=true
wb tailscale set --advertise-exit-node=true
wb tailscale set --advertise-exit-node=false
wb tailscale set --exit-node=100.100.5.2   # macOS 需 personal 图形版；也支持节点名称
wb tailscale set --exit-node=false        # 清除已选择的出口
wb tailscale set --accept-routes=true     # 接受子网路由，不必启用出口节点
```

`--exit-node=true` 没有指定哪台设备，因而不接受；本机提供出口请用 `--advertise-exit-node=true`。
官方 macOS 功能表注明开源 `tailscaled` 不支持使用其他出口节点，因此服务器模式下 Workbench
拒绝非空 `--exit-node`；仍可清空旧设置，也可提供出口。此限制不影响 Steam Deck。
提供出口仍需 Tailnet 管理端批准，其他设备不会因此自动切换出口。使用出口与提供出口不能同时启用。
设置通过原生 `tailscale set` 生效，不注销、不重启 daemon，不清空其他偏好。

首次运行新版 install/apply（Deck 为 apply/upgrade），或首次运行 `set`，会初始化上述三个默认值。
已有安装也会在第一次初始化时关闭这三项；`set` 显式指定的值优先。
成功后在 `Software/config/tailscale/defaults-applied.json` 记录服务器版初始化标记；
图形版单独使用 `personal-defaults-applied.json`，待应用可连接后初始化，旧服务的标记不会使图形版跳过默认设置。
实际选择由 Tailscale 自己持久保存。
后续 install/upgrade/apply 不再覆盖设置，单独修改 DNS 也不会改变出口选择。
首次登录明确传递这几个值，避免 `tailscale up` 的默认 DNS 设置将其改回 true。
更新 Workbench 源码不会更改 Tailscale 的 DNS 偏好。

### MagicDNS 与 Mihomo

在 Tailnet 已启用 MagicDNS 时，图形版可用 `wb tailscale set --accept-dns=true`
接受系统分域解析和搜索域，随后可用设备短名。若 Tailnet 另有全局 DNS 策略，
开启此选项也会接受该策略。用 `wb tailscale set --accept-dns=false` 恢复默认选择。
开源 macOS daemon 不会自动配置系统 DNS。

两个开关状态下，Mihomo 都把 `*.ts.net` 查询交给 `100.100.100.100`，并显式绑定
Tailscale 接口。启用 TUN 时，即使关闭 `accept-dns`，仍可使用设备完整域名。
已有的 tailnet LaunchAgent 每 60 秒核对路由和本机 Tailscale 地址。接口编号变化时，
它会热加载配置并保留当前模式和 TUN 开关。检测到断开或无法确认路由归属时，
Mihomo 对该后缀返回 REFUSED，待重新识别后恢复转发。

`wb mihomo check` 从当前 Tailnet 选取一台设备，将 Mihomo 的 A 记录与其 Tailscale IPv4
比对。TUN 或系统 DNS 接管开启时还会验证系统完整域名解析，使用原生搜索域时会验证短名。
检查不会修改网络偏好。Tailscale 未连接或 Tailnet 已关闭 MagicDNS 时会提示跳过。

### 日常使用：Mihomo 上网，Tailscale 访问远端局域网

```sh
wb tailscale set --accept-routes=true --exit-node=false --accept-dns=false
```

此时互联网流量继续由本机 Mihomo 分流，已批准的子网流量通过 Tailscale 子网路由器转发。
远端设备必须发布目标网段、启用转发并能访问目标；管理端必须批准路由且 grants/ACL 允许访问该网段。
例如目标 `172.16.85.55` 不在 `172.22.48.0/20` 中，需发布并批准覆盖目标的实际路由。
`--accept-routes` 与 exit-node 是独立设置，关闭出口不会关闭已接受的子网路由。
“Allow local network access”针对使用出口时访问本机所在局域网，不负责发布远端子网。

Mac 同时开启 Mihomo TUN 和 Tailscale exit-node 时，两者可能争用路由；实际排障中
Mihomo 的 DNS 地址 `198.18.0.2` 被送入 Tailscale 隧道，导致网页无法解析。
因此 `wb tailscale set --exit-node=<节点>` 会读取托管 Mihomo 的实时 TUN 状态，发现开启则拒绝设置，
提示先在控制页面关闭 TUN；控制 API 不可用但服务仍加载时，也不会假定安全。
清空出口和设置子网路由不受此检查限制。脚本不会自动开关 TUN 或修改系统路由。
通过 Tailscale 图形界面直接选择出口可绕过此保护，`wb tailscale check` 会诊断已出现的冲突。
退出出口模式后，可在 Mihomo 页面重新开启 TUN。

参考：[子网路由](https://tailscale.com/docs/features/subnet-routers)、
[与其他 VPN 共用](https://tailscale.com/docs/reference/faq/other-vpns)。

## 路由与访问

- 保留订阅分流；本机 `overrides.yaml` 保存从 Verge 导入的自定义规则、组和 DNS 设置。
- Tailscale 进程/域名直连，`100.64.0.0/10` 与 `fd7a:115c:a1e0::/48` 排除在 TUN 路由外。
- 局域网、教育网镜像直连；MagicDNS 的 `*.ts.net` 交给 `100.100.100.100`。
- TUN 使用 macOS `utun1024` 和 native DNS，不安装 Linux nftables 或 systemd-resolved 配置。
- 控制器仅监听 `127.0.0.1:9090`，混合代理端口为 `127.0.0.1:2080`。
- Mac 通过 Tailscale Serve 将 tailnet 的 TCP 9090 转发到本机控制器。
  其他已获 Tailnet 规则授权的设备访问 `http://<这台 Mac 的 Tailscale IP>:9090/ui/`。
  无需网页密码，不向普通局域网或公网开放；不使用 Funnel、不重置其他 Serve 服务。
- Tailscale 尚未登录时保留本机页面；用户登录后，LaunchAgent 每 60 秒检查并自动补齐转发。
  `wb mihomo apply` 也会立即尝试配置。9090 已被其他 Serve 服务占用时明确报错并保留原设置。
- `wb mihomo check` 会检查转发配置；远端还需 Tailnet grants/ACL 允许访问该设备的 TCP 9090。

Mac 没有移植 Steam Deck 的离线/认证门户状态机。遇到认证 Wi-Fi，可在网页关闭 TUN 完成认证后
重新打开；关闭 TUN 不会停止网页和核心。订阅更新不会覆盖当前网页选择的 mode/TUN 状态。

### Wi-Fi 切换后的网页恢复

相机热点、私密局域网和双网卡场景已启用[局域网回退](macos-lan-fallback.md)。
连接传输网络后可运行 `wb mihomo lan on` 暂停工作台的 Mihomo 联网维护，使用
`wb mihomo lan status` 查看状态，`wb mihomo lan off` 恢复自动管理。
加上 `--target=google.com` 或 `--target=172.16.85.55` 可查看[指定地址的路径](macos-lan-fallback.md#查看指定地址的路径)，
包括物理网口、系统路由、Mihomo 排除网段或活动连接、Tailscale 节点及子网路由。

- 网络变化后等待 12 秒。无物理默认出口、待认证或私密传输时暂停。普通新网络先通过物理接口
  对加密 DNS 服务做 TLS 握手验证，IPv4 使用 AliDNS 和 DNSPod，IPv6 使用 AliDNS 和 Google。
  首个成功即停止。全部失败时按 1、2、5 分钟退避，实际时间取决于 60 秒检查周期。
- 物理出口恢复后，在规则模式且 `utun1024` 已开启时，通过系统 DNS 和 TUN 请求 Google 的
  `generate_204` 与 GitHub 的 `robots.txt`，任一成功就停止。稳定联网时不持续访问这两个网站。
  每 60 秒还会检查日志最后 2 MiB，默认接口丢失并恢复 12 秒至 3 分钟内，若最近一分钟
  有跨越至少 5 秒的 6 次连接或解析错误，也会触发检查。
- 两个网页都失败时重新确认物理出口、连接标识和用户的代理状态。发生变化即放弃旧结果。
- 先清理 Mihomo 的 DNS 缓存并复测。仍失败时重新确认物理网络和运行状态，
  仅在配置支持保存节点选择时热加载本机配置一次，再复测。自动修复间隔至少 5 分钟。
  不切换节点、不修改系统 DNS 或 Tailscale 设置。热加载可能短暂中断连接。

可用 `wb mihomo fix network` 手动触发相同检查，无需等待日志信号和冷却时间。
用 `wb mihomo check` 检查完整分流和 MagicDNS。若网页仍失败，请检查当前代理节点和上游网络。
切网检查结果见 `~/Software/logs/mihomo-tailnet.log`，未触发时不写检查记录。

## 存放位置

| 内容 | 路径 |
| --- | --- |
| 核心下载及网页 | `~/Software/apps/mihomo`、`~/Software/apps/metacubexd` |
| 实际系统后台核心 | `/Library/Application Support/Workbench/mihomo/mihomo`，root 拥有 |
| 系统后台定义 | `/Library/LaunchDaemons/io.workbench.mihomo.plist` |
| 订阅、分流及运行缓存 | `~/Software/config/mihomo/`，目录 700，私密文件 600 |
| 核心日志 | `~/Software/logs/mihomo.log` |
| 每日订阅更新 | `~/Library/LaunchAgents/io.workbench.mihomo.subscription.plist`，04:10 |
| Tailscale 页面转发与切网检查 | `~/Library/LaunchAgents/io.workbench.mihomo.tailnet.plist`，登录后每 60 秒 |
| Tailscale 命令 | `~/Software/bin/tailscale`；服务器版链接到 Homebrew CLI，图形版包装应用内 CLI 并设置 `TAILSCALE_BE_CLI=1` |
| Tailscale 图形客户端 | `/Applications/Tailscale.app`，官网独立版 |
| Tailscale 模式记录 | `~/Software/config/tailscale/macos-mode.json` |
| Tailscale 系统服务 | `/Library/LaunchDaemons/sh.brew.tailscale.plist`；兼容旧版 `homebrew.mxcl.tailscale.plist` |
| Tailscale 日志 | `<Homebrew 前缀>/var/log/tailscaled.log` |

每日更新需要用户已登录；Mac 休眠期间不会主动唤醒。launchd 的日历任务在休眠结束后补跑，
断网时更新失败保留旧配置。系统后台可以在用户登录前运行，控制网页无需常驻 GUI。
首次配置页面转发需要用户登录；设置成功后 Tailscale Serve 使用 `--bg` 保存转发并随 Tailscale 恢复。

## 从 GUI 版迁移到 tailscaled

脚本检测到 `/Applications/Tailscale.app`、用户目录的同名应用或仍运行的 Network Extension 时，
会在启动新服务前停止并提示迁移。按官方建议，在本机退出并卸载旧应用、清空废纸篓、重启 Mac，
然后执行 `wb tailscale install --mode=server` 和 `wb tailscale apply`。不要通过待迁移的 Tailscale SSH 连接卸载旧版。
GUI 与开源 daemon 的身份存储不同，需重新登录，可能产生新的节点/IP；原设备记录由你在管理后台确认后处理。
脚本不自动删除旧身份数据，不同时运行两套 VPN。

如果此前用普通 `brew services start tailscale` 安装了用户服务，先运行 `brew services stop tailscale`。
如果用过 `tailscaled install-system-daemon`，先在本机运行
`sudo /usr/local/bin/tailscaled uninstall-system-daemon` 卸载旧服务定义（保留状态），再安装 Workbench 管理的系统服务。

安装时使用 Tailscale 自带的 `set --operator=<当前用户>` 授权本机用户操作 daemon，
以便 Mihomo 的后台任务配置 Serve，无需永久免密 sudo 规则。连接偏好、已有 Serve 端口和登录状态保留。
非交互安装会准备服务；需要首次登录时 `apply` 返回待完成状态，不无限等待浏览器授权。

## 从 tailscaled 迁移到个人图形版

在 Mac 本机终端运行 `sudo brew services stop tailscale`。用户级 Homebrew 服务使用
`brew services stop tailscale`；手动 `install-system-daemon` 服务使用
`sudo /usr/local/bin/tailscaled uninstall-system-daemon`。
停止服务不等于清除旧身份：首次安装图形版时，如果 `/Library/Tailscale` 中仍有
`tailscaled.state` 或 `profile-data`，脚本会停止并提示先处理，不会自动沿用旧身份。
已有图形版的日常更新允许保留其自身状态。

如果要完全重新登录，先备份需要保留的状态，再按
[官方卸载说明](https://tailscale.com/docs/features/client/uninstall) 清理旧客户端数据：
曾安装图形版的机器，应通过 Finder 删除应用并同意移除系统扩展，在系统设置中删除旧 VPN 配置，
按系统提示重启；停止服务后再处理 `/Library/Tailscale` 中的旧状态，以及系统钥匙串中的
`tailscale-machinekey`、`tailscale-logdata` 等 Tailscale 专用项目。
这些数据包含设备身份，不能只复制旧配置到新版本，脚本也不会自动删除。
用户 Library 容器里的 `.com.apple.containermanagerd.metadata.plist` 是 macOS 管理的注册元数据；
清除实际应用数据后，不能仅因该元数据拒绝删除就认定旧登录仍存在，也无需为此关闭 SIP。

确认旧服务、身份数据和系统网络配置处理完成后，执行 `wb tailscale install --mode=personal`
和 `wb tailscale apply`。安装脚本检查残留服务、运行进程及上述旧状态；存在冲突就停止。
图形版需要重新授权并登录，可能产生新的设备身份和 IP。
不要通过当前 Tailscale SSH 连接执行迁移。

开源 macOS daemon 不自动修改系统 DNS。Mihomo 开启 DNS 接管时已有 `*.ts.net` 转发规则；
未开启接管时，如需 MagicDNS，需要另行配置 DNS。脚本不会直接覆盖当前 Wi-Fi/以太网 DNS。

Tailscale 官方说明：[tailscaled on macOS（含 Homebrew 系统服务安装方法）](https://github.com/tailscale/tailscale/wiki/Tailscaled-on-macOS)、
[各 macOS 版本的区别与迁移要求](https://tailscale.com/docs/concepts/macos-variants)。

DNS 统一使用 `redir-host` 返回真实 IP；安装、Clash Verge 导入及订阅更新生成配置时，
覆盖订阅或旧本机覆写中的 `fake-ip` 模式，并移除 `fake-ip-*` 参数。
当前核心的 `/configs` 不返回 DNS 设置，也不支持通过 PATCH 修改 DNS。
Workbench 为 MetaCubeXD 增加兼容读取：增强模式从所选后端的
`ui/workbench-dns.json` 读取，并标注“已保存配置”；该文件包含 DNS 启用状态、模式和
已知默认解析器列表，每次成功生成配置后更新，不含订阅或带凭据的自定义解析器地址。
此时 DNS 表单只读；读取失败显示 `unknown`。
它不代表绕过 Workbench 手动加载的临时运行配置。配置页使用带版本的资源文件；
每次兼容层升级后，启动脚本会一次性清理该面板路径下的离线缓存并重载，保留本地设置。
旧页面仍显示 `fake-ip` 和空列表时，按 `⌘⇧R` 强制刷新，以加载缓存迁移脚本。
DNS 启动解析使用多个独立公共解析器；节点域名解析同时保留 UDP 备用，避免 DoH 不可达时
所有代理节点失效。验收需覆盖 AI 策略组的实际 HTTPS 请求，不能只检查 Google/Apple。
通用 `nameserver` 列表保留原有条目，并补入阿里 `https://dns.alidns.com/dns-query`、
腾讯 `https://doh.pub/dns-query`、Cloudflare `https://cloudflare-dns.com/dns-query`、
Google `https://dns.google/dns-query`。不再将校内 `172.16.213.102/.103` 放入通用列表；
已有校内域名和 MagicDNS 专用解析策略继续保留。AI 与 GitHub 下载域名使用经代理访问的公共 DoH，
HTTP/TLS/QUIC 嗅探同时覆盖实际目标地址，避免把错误的系统 DNS 地址交给代理。

组件清单固定 Mihomo 1.19.34、MetaCubeXD 1.276.0，使用官方发布包及 SHA256。
2026-11-23 排障时曾用签名校验通过的 Clash Verge 内置 1.19.33 恢复网络，旧版本保留
供回退。升级需使用当前 DNS、节点选择及 TUN 实测 AI 流量。全局 IPv6 关闭时 DNS IPv6 同步关闭。
迁移到 TUN 后会清除匹配旧 Verge 回环端口的系统代理，避免请求继续发送到已停止的服务。
