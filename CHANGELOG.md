# Changelog

本项目的版本号跟随被补丁的 Arke 版本；`custom.N` 表示同一 Arke 版本下的补丁/管理脚本迭代。

## 0.14.2-custom.1 — 2026-12-23

- 将 SolidWorks 缩略图三阶段补丁从 0.14.1 移植到官方 0.14.2（x64 便携版）。
- 新增 `specs/0.14.2.json`：
  - 官方包 SHA-256：`152ECC1B60B11FB12C65608CE736326C32B654D764F1341A57E3E3AFAB7AA3B3`
  - 补丁版 SHA-256：`3126DB945F755492CA2944982351FDE0B38376381A48211E1EC0B22D2693FCD4`
- 本机验证：详细信息列表行首 24px SolidWorks 缩略图正常；`.SLDASM`、`.SLDPRT` 右侧预览窗格显示 1600px 缩略图；大图标视图正常；`.hdr` 仍为原类型图标。
- 新增安装管理工具 `tools/arke_custom.py` 与 `manage.ps1` / `manage.cmd`：
  - `status`、`apply`、`restore --list`、`restore --version/--file`、`check-update`、`update`、`auto-update off/on`；
  - 严格校验官方哈希、每个补丁点原字节、补丁版哈希；更新前自动备份；未支持的新版默认拒绝覆盖。
- 将 Arke 设置 `update_auto` 设为 `false`（原设置备份在 `backups/settings/`），以后通过 `manage` 手动受控更新。
- 新增 `README.md`、`docs/how-it-works.md`、`docs/update-guide.md`、`docs/porting-guide.md`、`NOTICE.md`、`LICENSE`（AGPL-3.0）与验证截图。
- 已发布到 GitHub：<https://github.com/QFLyao/arke-custom>。

## 0.14.1-custom.3 — 2026-12-21（历史）

- 阶段一：`GetImage` 失败回退（`flags=8` 失败 → `flags=0` 重试）。
- 阶段二：详细信息列表行首 24px 真实缩略图，gap 从 12px 改为 4px 以对齐表头“名称”。
- 阶段三：右侧预览窗格对 `FileKind::Other` 走 `shell.video_thumbnail(path, 1600)`，`.SLDASM/.SLDPRT/.SLDDRW` 显示大图。
- 0.14.1 官方/补丁哈希与旧备份保留在安装目录的 `backup-0.14.1/`、`patches/`；本仓库 `specs/0.14.1.json` 可按官方 0.14.1 包离线重现同一补丁哈希。