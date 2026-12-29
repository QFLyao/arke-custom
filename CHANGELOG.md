# Changelog

本项目的版本号跟随被补丁的 Arke 版本；`custom.N` 表示同一 Arke 版本下的补丁/管理脚本迭代。

## 0.15.2-custom.2 — 2026-12-29

- 在 0.15.2 上恢复**详细信息视图行首 24px 缩略图**（此前 0.15.2-custom.1 结论为“无法恢复”，经复查源码与实测推翻）。
  - 补丁版 SHA-256 由 `D836A05F…0FB446E` 变为 `5DD7A2ECBD3192F6C79E4C7EB11A50181A51855C3D1E9605F21C456D00855826`；官方包哈希不变。
  - `specs/0.15.2.json` 新增 3 个操作（总数 5 个）：
    - `rows_thumbnails_flag` @ `0x134280D`：`render_rows` 内 `mov byte ptr [rsp+0x30],0` 的立即数 `0→1`，即 `media_for` 的 `thumbnails` 改为 `true`；
    - `rows_thumb_size_disp` @ `0x1342842`：行闭包 `mulss xmm0,[共享 16.0]` 的 disp32 改指向私有 `24.0f`（`instr_end 0x1342846`）；
    - `rows_thumb_size_float` @ `0x2F481A0`：在 `.text` 空洞写入 `24.0f`（`0x41C00000`）。
  - 原理复查：0.15.2 的 `render_rows` 仍然 `media_for → marks.images → Decoration::of → ItemIcon::Own → decor.visual` 消费媒体缩略图，只是 `media_for` 被传 `thumbnails=false`；此前“行首写死 `theme::icon()`、不再读缩略图”的判断有误。
- 本机验证（安装版、演示目录 `%TEMP%\arke-demo`、示例文件名）：详细信息行首 3 个 `.SLDPRT/.SLDASM/.SLDDRW` 均为真实缩略图（放大截图可见实体图，非类型图标）；右侧预览窗格正常；大图标视图不受影响；`.hdr` 仍为类型图标。
- 截图：新增 `docs/screenshots/0.15.2-details-rows.png`、`0.15.2-row-thumbnails-zoom.png`、`0.15.2-icons-small.png`（均使用演示文件名，不含真实工程文件名）。
- 已知取舍：0.15.2 的行首图标槽位仍按 `16 + 12 = 28px` 参与布局，24px 缩略图会轻微压入间距；文件名起点与表头“名称”对齐（未像 0.14.2 那样另打“间距 12→4”的补丁，实测无需）。

## 0.15.2-custom.1 — 2026-12-29

- 将 SolidWorks 缩略图补丁移植到官方 0.15.2（x64 便携版，2026-12-28 发布）。
- 新增 `specs/0.15.2.json`（2 个操作，取代 0.14.x 的 8 个操作）：
  - 官方包 SHA-256：`76E37C4E9DEBA407470CC51FE8DAD23609E622340F9C1F2379CFB150FDB2AA03`
  - 补丁版 SHA-256：`D836A05FEB4552893BEF8EF3E3FCE65D7F6E611E8502FA1F27A73ACC20FB446E`
  - 补丁点：`0x22A96C3` 的 `call [rax+0x18]` 改为跳板，跳板 `0x2F4038E`（38 字节）在首次 `GetImage` 失败时**不看 flags** 一律用 `flags=0` 重试。
- 本机验证：
  - 大图标视图 `.SLDASM/.SLDPRT/.SLDDRW` 显示真实缩略图（官方原版只有类型图标）；
  - 右侧预览窗格对这三类文件显示真实缩略图（官方原版是巨大的类型图标）；
  - `.hdr` 等系统没有缩略图提供程序的类型仍是原类型图标。
- 移植结论（写进 `docs/how-it-works.md` 与 `docs/porting-guide.md`）：
  - 0.14.x 阶段一的“仅 `flags==8` 才回退”在 0.15.2 不够用——预览路径传的 flags 不是 8，因此把跳板改成“任何失败都回退”，一次补丁同时覆盖图标视图与预览窗格；
  - 0.14.x 阶段三的 `ja` 分支补丁在 0.15.2 已不存在（`preview::load` 重写，新增 `handler_picture → windows_picture` 通道）；
  - **详细信息视图行首 24px 缩略图当时结论为“无法在 0.15.2 恢复”**（后续在 `0.15.2-custom.2` 中已推翻并恢复）。
- 管理脚本：状态/提示文案由“三阶段完整”改为“规格内补丁全部已应用”，`apply` 帮助文本同步；`status` 的“支持的补丁版”变为 `0.14.1, 0.14.2, 0.15.2`。
- 更新截图：`docs/screenshots/0.15.2-icons-and-preview.png`、`docs/screenshots/0.15.2-preview-pane.png`（演示目录与示例文件名，不含真实工程文件名）。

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