# 新版本补丁移植指南

当 Arke 发布新版本（例如 0.15.2）、`specs\` 里还没有对应规格时，按本文把补丁移植过去。整个过程是**只读分析官方包 + 写规格 + 本地验证**，最后才替换已安装的 `arke.exe`。注意：不同版本可恢复的效果不同，移植时以**实际能验证到的效果**为准，并在 README/CHANGELOG 里写清（0.15.2 起三个阶段都能恢复：图标视图缩略图、详细信息行首 24px 缩略图、预览窗格大图）。

## 1. 准备

- Windows x64，Python 3.10+（脚本本身只用标准库）
- 可选分析工具：`capstone`（`pip install capstone`）、`x64dbg` 或 WinDbg、`dumpbin`/`llvm-pdbutil`
- 从 Arke GitHub Release 下载：
  - x64 便携版 `arke-<版本>.exe`（补丁输入，必须用这个，不用 arm64/安装器）
  - `arke-<版本>.exe.sha256`
  - `arke-<版本>.pdb`（公开符号，便于对照函数）
- 源码：下载对应 tag 的源码包（例如 `v0.15.0` 的 `Arke-0.15.0`），对照 `list.rs`、`decor.rs`、`icons.rs`、`preview/load.rs` 等文件。

先把官方 exe 记录为变量（示例 PowerShell）：

```powershell
$ver = '0.15.0'
$work = Join-Path $env:TEMP "arke-port-$ver"
New-Item -ItemType Directory -Force $work | Out-Null
$official = Join-Path $work "arke-$ver.exe"
# 下载/复制官方 exe 到 $official，然后：
Get-FileHash -Algorithm SHA256 $official | Select-Object Hash
(Get-Item $official).Length
```

官方包哈希要与 Release `.sha256` 和 `specs\<版本>.json` 里的 `source.sha256` 完全一致，否则不要继续。

## 2. 解析 PE，确定节与文件偏移

0.14.2 的 `.text` 节是 `RVA=0x1000`、`RawOffset=0x400`，所以 `.text` 内：

```text
文件偏移 = RVA - 0xC00
```

新版本先用脚本或 PE 工具确认各节 RVA/raw 是否变化；`specs` 中的 `pe.text_rva`、`pe.text_raw` 要按实际填写，转换由 `tools/arke_custom.py` 的 `rva_to_offset()` 完成。

```python
import struct
d = open(r"path\to\arke-0.15.0.exe", "rb").read()
pe = struct.unpack_from("<I", d, 0x3C)[0]
nsec = struct.unpack_from("<H", d, pe + 6)[0]
opt = struct.unpack_from("<H", d, pe + 20)[0]
sh = pe + 24 + opt
for i in range(nsec):
    name = d[sh + i * 40: sh + i * 40 + 8].rstrip(b"\0")
    vs, va, rs, ro = struct.unpack_from("<IIII", d, sh + i * 40 + 8)
    print(name, hex(va), hex(ro), hex(rs))
```

`.pdata` 是异常处理函数表，可用来确认某条指令属于哪个函数；选 `CC` 空洞时要确保该范围**不落在任何 `.pdata` 函数范围内**，也不在跳转表/只读常量引用的数据里。

## 3. 定位并填写 8 个补丁操作

参考 [`specs/0.14.2.json`](../specs/0.14.2.json)。操作类型：

- `write`：从 `at` 开始，原字节必须等于 `expect`，写入 `data`（`data` 可比 `expect` 短，未写部分保持原样）；
- `rel32_call`：从 `at` 开始 5 字节，原字节 `expect` 是原调用，写入 `E8` + rel32 跳到 `target`；
- `rel32_disp`：`at` 是某条 RIP 相对指令的 disp32 字段，`instr_end` 是指令结束 RVA，写入 `target - instr_end` 的小端 32 位。

### 3.1 阶段一：`GetImage` 调用点与跳板

1. 源码位置：`crates/app/src/explorer/view/icons.rs` 的 `thumbnail_of` 请求闭包，搜索 `GetImage`、`SIIGBF_THUMBNAILONLY`、`SIIGBF_INCACHEONLY`。
2. 反汇编特征（0.14.2 在 `0x2087FB3`）：
   - 原字节 `FF 50 18 85 C0`（`call qword ptr [rax+0x18]; test eax,eax`），紧跟 `78 49`（`js`）；
   - 0.14.2 前后唯一锚点（可先验证在新版是否唯一）：
     ```text
     48 8b 01 4c 89 ca 48 c1 e2 20 4c 09 ca 4c 8d 4d e8 ff 50 18 85 c0
     ```
   - 如果锚点不唯一/变化，用 PDB 或 x64dbg 在 `icons.rs` 对应函数下断点，确认 `r8d`（flags）在调用前来自 `SIIGBF_THUMBNAILONLY` 路径，再记录调用点 RVA。
3. 跳板：0.14.2 的 46 字节跳板见 [how-it-works.md](how-it-works.md)。如果新版寄存器分配/栈帧变了（例如 `rdi`、`rbp-0x18` 不再对应原结构），要按反汇编重写跳板，原则是：
   - 保存/恢复必要的寄存器，保证栈 16 字节对齐；
   - 首次调用参数与原来完全一致；
   - 只在 `eax < 0` 且 flags 为 `8` 时，用 flags=0 重试同一工厂；
   - 返回前恢复原调用后的标志（至少 `test eax,eax` 的结果）并跳回原下一条指令。
4. 选一个长度 ≥50 字节的 `CC` 空洞（0.14.2 为 `0x2CCF10E`）。写入 `expect = "CC"*50`、`data = 跳板 hex`；跳板实际 46 字节，剩余 4 字节保持 `CC`。`rel32_call` 的 `target` 指向空洞起始。

### 3.2 阶段二 A：详细信息行缩略图开关

1. 源码：`crates/app/src/explorer/view/list.rs` 的 `render_rows`，找到 `media_for(..., false, ...)`（`thumbnails` 参数）。
2. 0.14.2 反汇编：`render_rows` 范围 `0x10F8A90–0x10F9473`，`media_for` 调用点在 `0x10F8CD0`；调用前：
   ```text
   c6 44 24 30 00          mov byte ptr [rsp+0x30], 0
   4c 8d 6d d8             lea r13, [rbp-0x28]
   4c 89 e9 / 48 89 fa     ...
   e8 ...                  call media_for
   ```
   要改的是立即数 `00`（0.14.2 中 RVA `0x10F8CC5`）→ `01`。
3. 注意：不要按固定 `rsp+0x30` 硬套到新版；新版栈帧大小可能变化，应以调用 `media_for` 前的参数槽为准，并用 `.pdata` 确认该指令确实属于 `render_rows`。

### 3.3 阶段二 B/C：24px 缩略图与表头对齐

> 0.15.2 的实际布局和 0.14.x 不同：行首尺寸是**标量 `mulss`**（不是 0.14.x 的 `mulps` 向量），而且实测**不需要**改间距（0.15.2 行首槽位仍按 28px 布局，24px 图轻微压入间距，文件名起点与表头仍对齐）。因此 0.15.2 只做 A + B，跳过 C。

1. 源码：`list.rs` 的 `render_rows` 行闭包，`decor.visual(entry, theme::icon(), theme::icon(), ui_scale)`；`theme::icon()` 是 `scaled!(icon, 16.)`，编译器把它 CSE 成一处「密度 × 16 ÷ 100」，同时喂给 `marks(…, icon, …)` 与 `visual` 的两个尺寸参数。
2. 定位 B（0.15.2）：
   - 在 `call media_for` 之后、`call marks` 之前找 `f3 0f 59 05 <disp32>`（`mulss xmm0, 16.0f`），0.15.2 为指令 `0x134283E`（disp 字段 `0x1342842`，结束 RVA `0x1342846`，原目标共享 `16.0f` @ `0x30061F0`），紧随 `f3 0f 5e 05`（`divss 100.0`）与 `f3 0f 11 44 24 48`（`movss [rsp+0x48], xmm0`）；
   - 在 `.text` 选 16 字节对齐的 `CC` 空洞（0.15.2 用 `0x2F481A0`，32 字节），写入 `24.0f`（`0000c041`）；
   - `rel32_disp` 指到空洞起始即可。
3. 不要修改共享的 `16.0f` / `12.0f` 常量：它们被其它界面路径引用，直接改会牵连别处。找空洞时若没有现成连续 `CC`，可寻找函数对齐填充、未被引用的 `CC` 区域，仍要确保不破坏 `.pdata`、跳转表或对齐要求。

### 3.4 阶段三：预览窗格 `FileKind::Other` 走缩略图分支

1. 源码：`crates/app/src/preview/load.rs` 的 `load` 函数（`match kind` / 跳转表）。0.14.2 函数范围 `0x1B9ED0–0x1BCE1B`，kind 在 `[rbp+0x488]`。
2. 反汇编模式：
   ```text
   movzx eax, byte ptr [rbp+kind_off]
   dec   eax
   cmp   eax, 6
   ja    <默认分支>          ; 0.14.2 为 0x1BAB18
   ```
   后面紧跟跳转表（0.14.2 基址 `0x3102630`），索引 2/3 指向 Video/Audio 分支（0.14.2 目标 `0x1BBE47`）。源码中确认 Video/Audio 分支调用 `shell.video_thumbnail(path, 1600)`。
3. 把 `ja` 的 6 字节改成跳向 Video/Audio 分支：
   ```text
   0F 87 <rel32>，rel32 = video_arm_rva - (ja_rva + 6)
   ```
   0.14.2 中 rel32=0x10，字节为 `0F 87 10 00 00 00`。先确认新版的 kind 枚举值与 0.14.2 一致（SolidWorks 仍为 `Other=15`，kind 8..15 走 `ja` 默认分支）。

## 4. 编写并验证 `specs\<版本>.json`

1. 复制 `specs\0.14.2.json` 为 `specs\<版本>.json`，修改：
   - `version`、`title`、`release_tag`、`asset_name`
   - `source.sha256` / `source.size` 为官方包
   - `pe.text_rva` / `pe.text_raw`
   - 8 个 operation 的 `at`、`expect`、`target`、`instr_end`、`data`
   - `patched.sha256` 先随便填 64 个 0 占位（或保留旧值），后面生成后回填。
2. 用调试模式生成测试 exe（会校验官方哈希、校验每个 `expect`，但跳过输出哈希校验并打印实际 SHA-256）：
   ```powershell
   cd 'D:\Program Files\win arkr\arke-custom'
   .\manage.cmd apply --from "$env:TEMP\arke-port-0.15.0\arke-0.15.0.exe" `
     --out "$env:TEMP\arke-port-0.15.0\arke-patched-test.exe" --ignore-result-hash
   ```
   如果某一步 `expect` 不匹配，错误信息会给出具体 `id`、RVA、期望字节和实际字节，回上一步检查偏移或原字节。
3. 把输出的 `SHA-256` 和文件大小填入 `patched.sha256` / `patched.size`，去掉 `--ignore-result-hash` 再生成一次，确认严格校验通过。
4. 用 `apply --from ... --out ...` 对官方包再生成一次，确认输出哈希与安装版候选一致；把官方包另存到 `backups\official-<版本>\arke.exe`（或运行一次 `update --dry-run` 后由脚本生成）。

## 5. 验证与提交

在把新版装到安装目录之前，先备份当前可用补丁版（`backups\` 里应已有）。然后逐项验证：

```powershell
# 先只生成，不替换
.\manage.cmd apply --from "<官方新版路径>" --out "$env:TEMP\arke-new-test.exe"
# 确认测试文件无误后，可临时替换安装目录来验证；或直接：
.\manage.cmd update --version 0.15.0 --dry-run
.\manage.cmd update --version 0.15.0 --force
```

启动 Arke，打开一个包含 `.SLDASM/.SLDPRT/.SLDDRW` 的目录（不要在测试中修改该目录内容）：

- [ ] 大图标视图：SolidWorks 文件显示真实缩略图（阶段一）
- [ ] 详细信息视图：行首为 24px 缩略图，文件名起点与表头“名称”对齐（阶段二）
- [ ] 右侧预览窗格：分别选中 `.SLDASM`、`.SLDPRT`、`.SLDDRW`，显示 1600px 预览图（阶段三）
- [ ] `.hdr` 等无缩略图类型仍为原文件图标，无崩溃/日志错误
- [ ] 关闭 Arke 后重新打开、切换视图，结果稳定
- [ ] 运行 `.\manage.cmd status`，确认显示 `<版本> 补丁版（规格内补丁全部已应用）`

验证通过后：

1. 更新 `README.md` 的“当前支持版本”表和截图说明；
2. 在 `CHANGELOG.md` 记录新增版本与验证结果；
3. 提交新 `specs\<版本>.json`、文档变更、必要截图（不要提交 `backups/`、`cache/`、`*.exe`、`*.pdb`）。

## 6. 排查提示

- **输出哈希不符**：确认是否漏了操作、`expect`/`data` 长度、`rel32` 计算基准（`rel32_call` 用 `at + 5`，`rel32_disp` 用 `instr_end`），以及是否误改共享常量。
- **补丁后崩溃/界面异常**：立即 `.\manage.cmd restore --list` 并恢复 `before-update-*` 或 `official-*` 备份；优先怀疑跳板寄存器/栈约定、空洞是否落在 `.pdata` 函数内、或选错 `name_block`/`mulss` 指令。
- **详情视图仍像类型图标**：先用放大截图确认（24px 在 100% 缩放下很小）；再检查 `media_for` 调用点是否确实改到当前版本 `render_rows` 的调用（可能有多个 `media_for` 调用者，网格与详情路径不同）。
- **预览没有图**：先测大图标是否已有真实缩略图，若大图标也没有，说明阶段一未生效或系统 SolidWorks 缩略图提供程序异常；若大图标有而预览无，检查阶段三 `ja` 是否跳到 Video/Audio 分支且阶段一已生效（阶段三依赖 1600px 生成回退）。

## 7. 参考：0.14.2 操作校验清单

| id | 类型 | RVA | 原字节（expect） | 目标/新数据 |
| --- | --- | --- | --- | --- |
| `stage1_getimage_call` | `rel32_call` | `0x2087FB3` | `FF 50 18 85 C0` | 跳 `0x2CCF10E` |
| `stage1_getimage_trampoline` | `write` | `0x2CCF10E` | `CC × 50` | 46 字节跳板 |
| `stage2a_rows_flag` | `write` | `0x10F8CC5` | `00` | `01` |
| `stage2b_size_vector` | `write` | `0x2CD9960` | `CC × 20` | `[24,24,0,0]`（16B） |
| `stage2b_size_mul_disp` | `rel32_disp` | `0x10FE130`（end `0x10FE134`） | `6C 9A C8 01` | `0x2CD9960` |
| `stage2c_gap_const` | `write` | `0x2CD9970` | `CC × 4` | `4.0f` |
| `stage2c_gap_mul_disp` | `rel32_disp` | `0x10CBCA6`（end `0x10CBCAA`） | `E6 AE CB 01` | `0x2CD9970` |
| `stage3_preview_ja` | `write` | `0x1BBE31` | `0F 87 E1 EC FF FF` | `0F 87 10 00 00 00` |

把这张表与 `specs\<版本>.json` 对照检查，可避免漏项或地址抄错。