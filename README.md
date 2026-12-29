# Arke Custom — SolidWorks 缩略图增强补丁

为 Windows 文件管理器 [Arke（Koimsurai/Arke）](https://github.com/Koimsurai/Arke) 增加与 SolidWorks 相关的缩略图显示增强。全部改动都是对官方 x64 便携版 `arke.exe` 的**最小定点二进制补丁**，不安装编译器、不修改系统组件。

本仓库地址：[QFLYao/arke-custom](https://github.com/QFLYao/arke-custom)

> 本仓库是本机安装管理目录，同时按可直接推送到 GitHub 的结构整理。上游 Arke 采用 **AGPL-3.0**，本仓库同样以 AGPL-3.0 发布，且不提交任何 Arke 二进制文件（脚本按官方 Release 下载并校验）。

**当前安装：Arke 0.15.2 补丁版**，大图标视图、详细信息视图行首与右侧预览窗格都能显示 SolidWorks 真实缩略图：

![0.15.2 详细信息行首缩略图与右侧预览](docs/screenshots/0.15.2-details-rows.png)

## 增强内容

上游在 0.15.x 重写了列表与预览的加载逻辑，因此各版本能恢复的效果不同；某个版本到底打了哪些补丁，以 `specs/<版本>.json` 里的操作列表为准。

| 效果 | 0.14.1 / 0.14.2 | 0.15.2 | 原理 / 现状 |
| --- | --- | --- | --- |
| 大图标、中图标视图缩略图 | 阶段一 | 回退补丁 | SolidWorks 缩略图提供程序对 `flags=8`（`SIIGBF_THUMBNAILONLY`）的未缓存生成请求返回 `0x8004B200`；失败时用 `flags=0` 重试同一 `IShellItemImageFactory`，让它回退到旧 `IExtractImage` 路径 |
| 右侧预览窗格大图 | 阶段三 | 回退补丁（自然达成） | 0.14.x 需把 `preview::load` 里 `FileKind::Other` 的 `ja` 分支改到 `shell.video_thumbnail(path, 1600)`；0.15.2 本身已有 `handler_picture → windows_picture` 通道，`GetImage` 不再失败就自然出图 |
| 详细信息视图行首 24px 缩略图 | 阶段二（A/B/C） | 3 处小补丁（A/B） | 0.15.2 的 `render_rows` 仍走 `media_for → marks.images → ItemIcon::Own → decor.visual` 链路，只是把 `media_for` 的 `thumbnails` 传成 `false`：把该立即数改成 `1`（A），再把行闭包里共享的 `16.0` 尺寸常量换成私有 `24.0`（B），行首即显示真实缩略图 |

0.15.2 上三种视图都能看实图：详细信息（`Ctrl+Shift+6`）行首是 24px 缩略图，大图标/中图标视图（`Ctrl+Shift+2` / `Ctrl+Shift+3`）是大幅缩略图，选中后右侧预览窗格显示同一张缩略图：

![0.15.2 大图标视图缩略图与右侧预览](docs/screenshots/0.15.2-icons-and-preview.png)

![0.15.2 预览窗格](docs/screenshots/0.15.2-preview-pane.png)

行首缩略图放大后可以看到是 SolidWorks 实体图，而不是类型图标（截图中的文件名均为演示用的“示例-*”，不含真实工程文件名）：

![0.15.2 行首缩略图放大](docs/screenshots/0.15.2-row-thumbnails-zoom.png)

说明：0.15.2 的行首图标槽位仍按 `16px + 12px 间距` 参与布局，24px 缩略图会略微压进间距（不改变文件名起点与表头“名称”的对齐）；0.14.2 的版本另外把间距从 12px 改成 4px，两种做法观感基本一致。

## 当前支持版本

| Arke 版本 | 官方原版 SHA-256 | 补丁版 SHA-256 | 状态 |
| --- | --- | --- | --- |
| **0.15.2** | `76E37C4E9DEBA407470CC51FE8DAD23609E622340F9C1F2379CFB150FDB2AA03` | `5DD7A2ECBD3192F6C79E4C7EB11A50181A51855C3D1E9605F21C456D00855826` | **当前安装**：图标视图 + 详细信息行首 24px 缩略图 + 预览大图，已在本机验证 |
| 0.14.2 | `152ECC1B60B11FB12C65608CE736326C32B654D764F1341A57E3E3AFAB7AA3B3` | `3126DB945F755492CA2944982351FDE0B38376381A48211E1EC0B22D2693FCD4` | 历史版本：三阶段完整（含详细信息行首缩略图），规格可离线重现 |
| 0.14.1 | `7B7EE2A1FF84917B2829C230576EB20BFF2ABEFDE82AFCDB57F7DF8CB8392D8C` | `F8AC675F90E826A6815D6DD866A594CD02137E8DDECD18DE6BAEAF9F5995E690` | 历史版本，已记录规格，可离线打补丁 |

补丁结果与官方包的字节差异、完整原理和验证过程见 [docs/how-it-works.md](docs/how-it-works.md)。

## 安装管理

本机仓库位于 `D:\Program Files\win arkr\arke-custom\`，紧挨着 `D:\Program Files\win arkr\arke.exe`。脚本默认自动读取上一级目录的 `arke.exe`；如果仓库放在别处，可用 `--exe`、`--install-dir` 或环境变量 `ARKE_DIR` 指定。

### 前置条件

- Windows x64 + 已安装 Arke
- Python 3（仅使用标准库，无需 `pip install`）
- 首次使用建议用 `manage.cmd`（不受 PowerShell 执行策略影响）；也可以直接运行 `python tools\arke_custom.py ...`

### 常用命令

```powershell
# 在 D:\Program Files\win arkr\arke-custom 下执行

.\manage.cmd status                     # 查看版本、哈希、进程、自动更新开关
.\manage.cmd check-update               # 查询 GitHub 最新 Release 与补丁支持情况
.\manage.cmd update --force             # 下载官方最新版 -> 校验 -> 备份 -> 打补丁 -> 安装
.\manage.cmd apply --force              # 当前安装是官方原版时，套该版本规格里的补丁
.\manage.cmd restore --list             # 查看仓库里的 exe 备份
.\manage.cmd restore --version 0.14.2 --force   # 恢复 0.14.2 官方原版
.\manage.cmd auto-update off --force    # 关闭 Arke 内置自动更新（本机已关闭）
.\manage.cmd auto-update on --force     # 重新开启内置自动更新（不建议）
```

PowerShell 用户也可以用 `.\manage.ps1 status` 等，参数完全相同。`--force` 表示允许脚本结束正在运行的 `arke.exe` 进程；不加时若 Arke 正在运行，脚本会提示先退出，不会强行结束。

### 安装 / 回退逻辑

- `apply`：先校验输入文件的 SHA-256 必须等于规格里的官方原版哈希，再校验每个补丁点的原始字节，生成后校验补丁版哈希，全部通过才原子替换 `arke.exe`；替换前自动备份当前版本。
- `update`：默认只安装**已有补丁规格**的版本。上游发布新版但尚未写好规格时，脚本会拒绝覆盖安装，以免丢失 SolidWorks 增强；此时可以按 [docs/porting-guide.md](docs/porting-guide.md) 移植新版本，或临时加 `--allow-unsupported` 安装官方版（会暂时失去增强）。
- `restore`：恢复 `backups\official-<版本>\arke.exe`、安装目录旁的 `backup-<版本>\install\arke.exe`，或 `--file` 指定的任意备份；恢复前也会备份当前 exe。
- 任何一步校验失败都会中止，不写入安装目录；需要回滚时用 `restore --list` 找到备份再恢复。

## 更新策略（重要）

Arke 内置自动更新开启时，新版本发布后会**直接替换 `arke.exe`**（旧文件通常被保留为 `arke.exe.kept`），二进制补丁会随之丢失。因此本机的管理方式是：

1. **关闭 Arke 内置自动更新**：`update_auto` 已设为 `false`（原设置已备份到 `backups\settings\`）。
2. **只用 `manage` 更新**：`check-update` 查看新版是否已支持；`update --force` 完成“下载官方包 → 校验 SHA-256 → 备份 → 套补丁 → 校验 → 替换”。
3. **上游出新版时**：
   - 已有 `specs\<版本>.json`：直接 `.\manage.cmd update --force`；
   - 还没有规格：先不要更新（脚本默认也会拒绝），按 [docs/porting-guide.md](docs/porting-guide.md) 补充规格后再更新。
4. 如果曾手动运行官方安装包或自动更新把补丁覆盖了：`status` 会显示“官方原版”或“未识别版本”；同版本官方原版可直接 `apply --force`，更高新版则需先移植规格，或先 `restore --version 0.14.2 --force` 回到 0.14.2 补丁时代。

完整的日常更新、回退和异常处理见 [docs/update-guide.md](docs/update-guide.md)。

## 目录结构

```text
arke-custom/
├─ README.md                 本文件：效果、支持版本、安装与更新入口
├─ LICENSE                   AGPL-3.0（与上游 Arke 一致）
├─ NOTICE.md                 上游归属、修改声明与 GitHub 发布注意事项
├─ CHANGELOG.md              版本记录
├─ manage.ps1 / manage.cmd   命令行包装脚本
├─ tools/
│  └─ arke_custom.py         补丁、状态、更新、回退、自动更新开关（Python 标准库）
├─ specs/
│  ├─ 0.15.2.json            当前版本：官方/补丁哈希与 GetImage 回退补丁（2 个操作）
│  ├─ 0.14.2.json            历史版本：三阶段 8 个补丁操作
│  └─ 0.14.1.json            历史版本规格
├─ docs/
│  ├─ how-it-works.md        各版本补丁原理、偏移、汇编与验证
│  ├─ update-guide.md        更新/回退操作手册
│  ├─ porting-guide.md       新版本补丁移植步骤
│  └─ screenshots/           验证截图
├─ backups/                  运行时生成（官方原版、更新前备份、设置备份；不提交 Git）
└─ cache/                    运行时生成（官方 Release 下载缓存；不提交 Git）
```

> 安装目录旁原有的 `patches\`（0.14.1 手工补丁脚本、说明、旧版 exe 副本与 `stage3-preview-pane.png`）以及 `backup-0.14.1\`、`backup-0.14.2\` 属于历史备份，**新流程统一使用 `arke-custom`**，无需再手动操作这些旧脚本；`restore --version` 在没有仓库备份时仍会自动回退查找 `backup-<版本>\install\arke.exe`。

## 发布与许可说明

- `.gitignore` 已排除 `backups/`、`cache/`、`*.exe`、`*.pdb`，不会把 60MB 的 exe 或本地备份推上去。
- 上游 Arke 是 **AGPL-3.0**。本仓库包含 LICENSE（AGPL-3.0 原文）与 NOTICE.md；只分发脚本、规格、文档和截图，不分发 Arke 二进制。若以后要发布修改后的 `arke.exe`，需自行确认 AGPL-3.0 的对应源码提供义务。
- 截图已裁掉本机用户名/工作目录地址；如仍介意文件名，可在推送前换成自己的演示文件截图。
- 仓库名、简介和 Release 说明可直接使用本 README 开头两段；首个 Release 建议只附带脚本/文档源码包，不附带 exe。

## 已知小限制

- 如果之后在 Arke 设置里开启“显示复选框”，0.14.x 的详细信息首列可能比表头靠左约 8px（源于 `name_block` 统一使用 4px 间距，而表头复选框宽度未同步修改）。当前设置 `show_checkboxes=false`，不受影响；0.15.2 不再改间距，无此问题。
- 补丁针对 x64 便携版 `arke-<版本>.exe` 的固定哈希；官方安装器安装出来的同版本是按同一 Release 打包的同一 exe，但如果上游重新打包导致哈希变化，`apply`/`update` 会因哈希不匹配而拒绝，需要在 `specs` 里核对后更新。
- 阶段一 / 0.15.2 的回退补丁会让所有失败的 `GetImage` 调用（任何 flags）重试一次 `flags=0`；对普通文件即使仍无缩略图也只是返回类型图标，行为与之前一致，代价是每个失败项多一次 shell 调用。