# 更新与回退操作手册

本手册对应 `tools/arke_custom.py`（由 `manage.ps1` / `manage.cmd` 调用）。目标是：**Arke 推出新版时，升级到新版但不丢失 SolidWorks 缩略图增强**；若新版尚未移植补丁，则默认不覆盖，避免静默退化。

## 1. 为什么不能直接让 Arke 自动更新

Arke 内置自动更新（设置项 `update_auto`）会直接替换安装目录里的 `arke.exe`，旧文件一般保留为 `arke.exe.kept`。我们的缩略图增强是对 `arke.exe` 的二进制补丁，因此自动更新等于把补丁版覆盖为官方未补丁版。

本机已经做的处理：

- 将 `%APPDATA%\Arke\settings.json` 中的 `update_auto` 设为 `false`；
- 原设置备份在 `arke-custom\backups\settings\settings-before-auto-update-20261223-090404.json`；
- 以后更新都由 `manage` 脚本负责，并可在 `status` 中确认“内置自动更新：已关闭”。

如果以后想恢复内置自动更新：

```powershell
.\manage.cmd auto-update on --force
```

不建议开启；开启后请自行留意 Arke 是否把补丁版覆盖，并在覆盖后按本文第 5 节处理。

## 2. 日常更新流程

先确认当前状态并检查上游：

```powershell
cd 'D:\Program Files\win arkr\arke-custom'
.\manage.cmd status
.\manage.cmd check-update
```

### 情况 A：最新版本已支持（`specs\<版本>.json` 存在）

`check-update` 会打印“已支持 `<版本>`，可运行 update --force 自动更新并打补丁”。执行：

```powershell
.\manage.cmd update --force
```

脚本按顺序做这些事：

1. 请求 GitHub API，取最新非预发布 Release（或 `--version X.Y.Z` 指定的版本）；
2. 在 `specs\` 中查找该版本规格；找不到默认直接拒绝（见情况 B）；
3. 找 x64 便携资产 `arke-<版本>.exe`，下载 `arke-<版本>.exe.sha256` 并解析校验值（若网络拿不到 `.sha256`，会用规格里固定的官方哈希兜底）；
4. 下载官方 exe 到 `cache\<版本>\`，校验下载文件的 SHA-256；同时对比 Release 校验和与规格里的官方哈希，两者不一致会拒绝；
5. 先在内存中按规格修改并验证补丁版 SHA-256；
6. 如 Arke 正在运行，`--force` 会结束 `arke.exe` 进程；不加 `--force` 则报错并提示先手动退出；
7. 把当前安装的 exe 备份到 `backups\before-update-<状态>-<时间>\arke.exe`，把官方包备份到 `backups\official-<版本>\arke.exe`；
8. 原子替换安装目录的 `arke.exe`，再次校验 SHA-256；
9. 打印新版本、补丁版哈希，提示可以启动 Arke。

任何一步失败都不会覆盖安装目录的 `arke.exe`。

### 情况 B：最新版本尚未支持（没有对应规格）

脚本默认输出类似：

```text
错误：Arke 0.15.0 尚无补丁规格（specs/0.15.0.json）。为避免更新后丢失 SolidWorks 缩略图增强，默认不安装该版本。
```

此时有两种选择：

1. **推荐：先移植补丁规格，再更新**
   - 按 [porting-guide.md](porting-guide.md) 为新版写 `specs\0.15.0.json`，本地验证；
   - 再次执行 `.\manage.cmd update --force`（或 `--version 0.15.0 --force`）。
2. **暂时先用官方新版（会暂时失去增强）**
   ```powershell
   .\manage.cmd update --force --allow-unsupported
   ```
   脚本会校验官方校验和、备份当前补丁版再安装官方原版。之后 SolidWorks 缩略图增强暂不可用，等规格移植后再运行 `apply --force` 即可；旧补丁版可从 `backups\before-update-*\arke.exe` 用 `restore --file` 找回。

## 3. 试运行与离线安装

```powershell
# 只下载、校验并生成补丁版测试文件，不动安装目录
.\manage.cmd update --dry-run
.\manage.cmd update --version 0.14.2 --dry-run

# 已有官方 exe 时，先生成补丁版到其它路径（不改安装目录）
.\manage.cmd apply --from 'D:\Downloads\arke-0.14.2.exe' --out 'D:\Downloads\arke-patched-test.exe'

# 确认无误后，把补丁版应用到安装目录（当前安装需要是官方原版，或由 --from 指定官方原版）
.\manage.cmd apply --from 'D:\Downloads\arke-0.14.2.exe' --force
```

如果下载 GitHub 较慢或受限，可以浏览器手动下载 `arke-<版本>.exe`，确认 SHA-256 后用 `apply --from`；`apply` 仍会校验官方哈希和每个补丁点。

## 4. 查看状态、备份与回退

### 4.1 查看状态

```powershell
.\manage.cmd status
```

输出示例（当前本机）：

```text
Arke 路径    : D:\Program Files\win arkr\arke.exe
文件大小     : 67464704 字节
SHA-256      : 5DD7A2ECBD3192F6C79E4C7EB11A50181A51855C3D1E9605F21C456D00855826
文件版本     : 0.15.2
状态         : 0.15.2 补丁版（规格内补丁全部已应用）
进程         : 未运行
内置自动更新 : 已关闭
支持的补丁版 : 0.14.1, 0.14.2, 0.15.2
```

状态可能是：

| 状态 | 含义 | 建议 |
| --- | --- | --- |
| `<版本> 补丁版（规格内补丁全部已应用）` | 哈希匹配已支持版本的补丁版 | 正常 |
| `<版本> 官方原版（未打补丁）` | 哈希匹配某版本的官方原版 | 运行 `apply --force` |
| `未识别版本（可能是官方新版、其它版本或已修改文件）` | 不是已知官方原版或已知补丁版 | 若为新版先移植；若被手动改坏，用 `restore` 恢复备份 |

### 4.2 列出备份

```powershell
.\manage.cmd restore --list
```

备份目录结构：

```text
backups\
├─ official-0.14.2\arke.exe              # 0.14.2 官方原版（restore --version 0.14.2 默认用它）
├─ official-0.14.1\arke.exe              # 若曾用 apply/update 处理过 0.14.1 会出现
├─ before-apply-<时间>\arke.exe           # apply 替换前的当前版本
├─ before-restore-<时间>\arke.exe
├─ before-update-<状态>-<时间>\arke.exe   # update 替换前的当前版本
└─ settings\settings-before-auto-update-<时间>.json
```

> 如果仓库里没有某版本官方备份，`restore --version` 还会检查安装目录旁边的 `backup-<版本>\install\arke.exe`（本机旧备份保留着）。

### 4.3 回退命令

```powershell
# 恢复 0.14.2 官方原版（脚本会自动先备份当前 exe）
.\manage.cmd restore --version 0.14.2 --force

# 从任意备份文件恢复（例如找回更新前的补丁版）
.\manage.cmd restore --file 'D:\Program Files\win arkr\arke-custom\backups\before-update-patched-20261223-090000\arke.exe' --force
```

`restore` 不加 `--force` 时同样要求 Arke 已退出；恢复前会把当前 exe 备份到 `backups\before-restore-<时间>\`，所以回退本身也可再回退。

## 5. 被内置自动更新/官方安装包覆盖后怎么办

1. 运行 `.\manage.cmd status`：
   - 如果显示 `<版本> 官方原版（未打补丁）` 且该版本有规格（例如 0.14.2）：直接运行 `.\manage.cmd apply --force` 恢复补丁，哈希会回到已知补丁版。
   - 如果显示“未识别版本”，说明是尚未支持的新版（或文件被改动）。先不要继续写入；按 [porting-guide.md](porting-guide.md) 处理，或先用 `restore` 回到已有规格的版本：
     ```powershell
     .\manage.cmd restore --version 0.14.2 --force
     ```
2. 若系统里残留 `arke.exe.kept`，它是自动更新留下的旧版副本，不属于本工具管理；如需使用，可先校验其哈希再决定是否 `restore --file`。

## 6. 命令参考

| 命令 | 说明 |
| --- | --- |
| `status` | 查看安装路径、大小、SHA-256、文件版本、识别状态、进程、自动更新开关、支持版本 |
| `apply [--from FILE] [--out FILE] [--force]` | 给官方原版套该版本规格里的补丁；`--out` 只生成不替换；`--from` 指定官方源文件 |
| `apply ... --ignore-result-hash` | 仅移植新版本时用：跳过输出哈希校验并打印实际哈希（不能单独替代正式规格） |
| `restore --list` | 列出 `backups\` 下的 exe 备份及识别结果 |
| `restore --version VER [--force]` | 恢复指定版本官方原版 |
| `restore --file PATH [--force]` | 从任意备份文件恢复 |
| `check-update` | 查询 GitHub 最新 Release、x64 资产、当前安装与补丁支持情况 |
| `update [--version latest] [--force] [--dry-run] [--allow-unsupported]` | 下载官方版 → 校验 → 备份 → 打补丁 → 安装；默认拒绝未支持的新版 |
| `auto-update off\|on [--force]` | 切换 Arke 设置 `update_auto`，修改前备份 `settings.json` |

通用路径参数：`--exe PATH`、`--install-dir DIR`，或环境变量 `ARKE_DIR`。默认取仓库上一级目录的 `arke.exe`（本机即 `D:\Program Files\win arkr\arke.exe`）。

## 7. 常见问题

**Q：更新时提示无法读取 `.sha256` 文件，会有风险吗？**
A：如果该版本已有规格，脚本会打印提示并改用规格里固定的官方 SHA-256 校验下载文件；规格哈希来自已验证的官方包，安全性与 `.sha256` 一致。如果该版本没有规格，则不会降级为无校验下载，会直接报错。

**Q：`update` 会不会动我的 Arke 设置/标签/最近文件？**
A：不会。`update` 只替换 `arke.exe`，配置文件（`%APPDATA%\Arke\`）保持不动；`auto-update off/on` 只改 `settings.json` 的 `update_auto` 字段，并先备份原设置。

**Q：GitHub API 限流怎么办？**
A：可设置环境变量 `GITHUB_TOKEN`（或 `GH_TOKEN`）后重试；未认证时每 IP 每小时 60 次，日常 `check-update` 足够。

**Q：脚本需要管理员权限吗？**
A：写 `D:\Program Files\win arkr\arke.exe` 需要对该目录有写权限。本机当前用户可直接写；如果换到受 UAC 保护的 `C:\Program Files`，请在具有写权限的终端运行，或设置 `ARKE_DIR` 指向实际目录。