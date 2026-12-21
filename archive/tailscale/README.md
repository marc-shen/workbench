# Tailscale 访问策略备份

[2026-12-21 的策略快照](policy-2026-12-21.hujson) 来自 `marc-shen.github` 的
[Access controls → JSON editor](https://console.tailscale.com/admin/acls/file)。
文件保留了网页中的注释和尾逗号，格式为 HuJSON。

后续备份时，将编辑器全文另存为 `policy-YYYY-MM-DD.hujson`。
仓库不会自动应用这些快照。恢复前先确认当前 Tailnet，备份线上版本，
再将快照全文粘贴到编辑器，通过 **Preview changes** 核对差异后再保存。

快照包含自建 DERP 的公网地址、证书指纹和访问规则，公开分享前请检查这些信息。
