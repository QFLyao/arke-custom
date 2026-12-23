# NOTICE / 上游归属与许可

## 上游项目

- 名称：**Arke**（Windows 文件管理器）
- 作者/维护者：Koimsurai
- 仓库：<https://github.com/Koimsurai/Arke>
- 许可：**GNU Affero General Public License v3.0（AGPL-3.0）**
- 许可原文见本仓库 [`LICENSE`](LICENSE)（取自上游仓库 `main` 分支的 LICENSE，2026-12-23 获取）。

## 本仓库的修改

本仓库（`arke-custom`）是第三方的补丁与管理脚本集合，与上游作者无关，也未获得上游官方背书。它通过二进制补丁修改官方 x64 便携版 `arke.exe`，实现：

1. `IShellItemImageFactory::GetImage` 在 SolidWorks 缩略图提供程序返回 `0x8004B200` 时，以 `flags=0` 重试回退；
2. 详细信息列表行首显示 24px 真实缩略图并调整文件名字距以对齐表头；
3. 右侧预览窗格对 `FileKind::Other`（含 `.SLDASM/.SLDPRT/.SLDDRW`）走系统大缩略图分支。

修改只影响本机安装的 `arke.exe` 副本；本仓库不包含、也不分发 Arke 的 exe、pdb 或其修改版二进制。`tools/arke_custom.py` 仅从官方 GitHub Release 下载官方包，并在本地校验 SHA-256 后套用 `specs/*.json` 中的补丁操作。

## 许可与再分发注意

- 本仓库的脚本、补丁规格和文档同样以 **AGPL-3.0** 提供，见 `LICENSE`。
- 如果你把本仓库发布到 GitHub：
  - 请保留本 `NOTICE.md` 与 `LICENSE`；
  - `.gitignore` 已排除 `backups/`、`cache/`、`*.exe`、`*.pdb`，默认不要提交 Arke 二进制；
  - 如未来需要发布修改后的 `arke.exe`（或安装包），请先评估 AGPL-3.0 对“对应源码”的要求：需要向接收者提供可对应到该二进制的完整源码（包括你的修改）及许可文本。最省事的做法是本仓库只发布脚本/规格/文档，让使用者自行从官方 Release 下载并打补丁。
- 截图中的文件列表来自本机测试目录，已裁掉用户名、侧边栏与路径栏；推送到公开仓库前建议再检查文件名是否适合公开。
- “Arke”名称及相关权利归其上游作者所有；本仓库仅用于说明兼容的修改。

## 上游 Release 资源

脚本默认访问：

- API：`https://api.github.com/repos/Koimsurai/Arke/releases/latest`
- x64 便携包：`https://github.com/Koimsurai/Arke/releases/download/v<版本>/arke-<版本>.exe`
- 校验文件：`.../arke-<版本>.exe.sha256`

若 GitHub 访问受限，可手动下载官方 exe 后使用 `manage.cmd apply --from <官方exe路径> --force` 离线打补丁。