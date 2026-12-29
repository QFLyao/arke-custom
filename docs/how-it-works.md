# 修改原理与补丁规格（0.14.x / 0.15.2）

本文说明 `arke-custom` 对 Arke 所做的二进制修改：为什么改、改了哪里、改完为什么能达到效果，以及本机验证记录。机器可读的补丁操作在 [`specs/0.15.2.json`](../specs/0.15.2.json)（当前安装）与 [`specs/0.14.2.json`](../specs/0.14.2.json)、[`specs/0.14.1.json`](../specs/0.14.1.json)（历史版本）。0.15.2 的差异与移植过程见第 8 节。

## 1. 总体思路

Arke 是 Rust + 原生 Win32 的 Windows 文件管理器。对 SolidWorks 文件有三处限制，分别位于“系统缩略图获取”“详细信息列表行”“右侧预览窗格”。我们只修改官方 x64 `arke.exe` 的 `.text` 节：

- 不改 PE 头、节表、导入表，不改任何签名或版本资源；
- 不新增节，跳板/常量放在 `.text` 节内已验证为 `0xCC` 填充的空闲字节中；
- 所有补丁点先校验原字节、整个输入先校验官方 SHA-256、输出再校验补丁版 SHA-256；
- 任何校验失败都拒绝写入。

在 0.14.2 中，`.text` 节 `RVA=0x1000`、`RawOffset=0x400`，因此 `.text` 内 `文件偏移 = RVA - 0xC00`。

## 2. 阶段一：`IShellItemImageFactory::GetImage` 失败回退

### 2.1 问题

Arke 在 `crates/app/src/explorer/view/icons.rs` 的 `thumbnail_of` 请求闭包中调用 `IShellItemImageFactory::GetImage`，并使用：

- 未缓存文件的生成请求：`flags = 8`（`SIIGBF_THUMBNAILONLY`，`SIIGBF_RESIZETOFIT` 本身为 0）；
- 缓存请求：`flags = 0x18`（`SIIGBF_INCACHEONLY | SIIGBF_THUMBNAILONLY`）。

SolidWorks 的 `sldthumbnailprovider.dll` 对未缓存文件的 `GetImage(..., flags=8, ...)` 返回 `0x8004B200`（失败），但它的旧 `IExtractImage` 接口实际可以生成真实预览。原生资源管理器在 `GetImage` 失败后会回退到旧接口，Arke 原版没有回退，所以大图标、列表和预览都拿不到真实缩略图。

### 2.2 改法

把原调用点的 5 字节：

```asm
FF 50 18          call qword ptr [rax+0x18]   ; GetImage
85 C0             test eax, eax               ; 原指令的一部分，供后面的 js 判断
```

改成一条 5 字节 `call`，跳到 `.text` 内 `0xCC` 空洞里的 46 字节跳板：

```text
E8 <rel32>        call 跳板（RVA 0x2CCF10E）
```

跳板逻辑（字节与汇编见下表）：

1. `push rcx`：替代原调用时保持 16 字节栈对齐，确保跳板内再次 `call [rax+0x18]` 时 `rsp % 16 == 0`；
2. 保存原始参数：`r14d = r8d`（请求的 flags）、`rbx = rdx`（`SIZE` 指针）；
3. 按原逻辑调用一次 `[rax+0x18]`；
4. `test eax, eax` 成功（`eax >= 0`）直接跳到收尾；
5. 失败且原始 flags 恰好为 `8` 时，重走对象链取得同一 `IShellItemImageFactory`（`mov rax,[rdi]; mov rcx,[rax]; mov rax,[rcx]`），以 `r8d=0`（`SIIGBF_RESIZETOFIT`）重试，其他参数保持不变；
6. 收尾 `test eax, eax; pop rcx; ret`，跳回原函数中紧接被替换 5 字节之后的指令。`test` 的结果保留给原代码后面的成功/错误分支使用。

跳板 46 字节（十六进制）：

```text
51 45 89 C6 48 89 D3 FF 50 18 85 C0 79 1C 41 83 FE 08 75 16
48 8B 07 48 8B 08 48 8B 01 48 89 DA 4C 8D 4D E8 45 31 C0
FF 50 18 85 C0 59 C3
```

逐字节对应：

| 字节 | 汇编 | 说明 |
| --- | --- | --- |
| `51` | `push rcx` | 栈对齐 |
| `45 89 C6` | `mov r14d, r8d` | 保存 flags |
| `48 89 D3` | `mov rbx, rdx` | 保存 `SIZE` |
| `FF 50 18` | `call qword ptr [rax+0x18]` | 第一次 `GetImage` |
| `85 C0` | `test eax, eax` | 判断 HRESULT |
| `79 1C` | `jns done` | 成功直接收尾（相对跳转 +0x1C） |
| `41 83 FE 08` | `cmp r14d, 8` | 仅处理 `SIIGBF_THUMBNAILONLY` |
| `75 16` | `jne done` | 其它 flags 失败维持原行为 |
| `48 8B 07 / 48 8B 08 / 48 8B 01` | `mov rax,[rdi] / mov rcx,[rax] / mov rax,[rcx]` | 重新取工厂接口 |
| `48 89 DA` | `mov rdx, rbx` | 恢复 `SIZE` |
| `4C 8D 4D E8` | `lea r9, [rbp-0x18]` | 输出 `HBITMAP` 的局部变量 |
| `45 31 C0` | `xor r8d, r8d` | `flags = 0`（`SIIGBF_RESIZETOFIT`） |
| `FF 50 18` | `call qword ptr [rax+0x18]` | 第二次 `GetImage`（触发旧接口回退） |
| `85 C0` | `test eax, eax` | 以重试结果供原函数判断 |
| `59 / C3` | `pop rcx / ret` | 返回原调用点之后 |

> 说明：该回退发生在缩略图请求闭包内，没有文件路径参数，因此不按扩展名筛选；对普通文件，如果本来就没有缩略图，重试通常仍返回类型图标，观感与原来一致。

### 2.3 0.14.2 地址

| 内容 | RVA | 文件偏移 | 原字节 | 新内容 |
| --- | --- | --- | --- | --- |
| `GetImage` 调用点 | `0x2087FB3` | `0x20873B3` | `FF 50 18 85 C0` | `E8 56 71 C4 00`（跳到 `0x2CCF10E`） |
| 跳板空洞 | `0x2CCF10E` | `0x2CCE50E` | 50 字节 `CC` | 46 字节跳板 + 4 字节 `CC` |

## 3. 阶段二：详细信息列表行首 24px 真实缩略图

### 3.1 问题

原版详细信息列表的 `render_rows`（`crates/app/src/explorer/view/list.rs`）调用 `media_for` 时传入 `thumbnails = false`，因此行首总是走 16px 文件类型图标路径；即使系统有真实缩略图也不会显示。

### 3.2 三处小改动

| 子项 | 做法 | 原因 |
| --- | --- | --- |
| 2A：打开缩略图开关 | 把 `render_rows` 里传给 `media_for` 的 `thumbnails` 标志从 `0` 改成 `1` | 行首开始请求真实缩略图；缩略图提供程序仍由设置里的“显示缩略图”（`show_thumbnails`）控制 |
| 2B：缩略图放大到 24px | 行闭包原本用共享向量 `[16.0, 16.0, 0.0, 0.0]` 计算尺寸（`mulps xmm3, [rip+disp]`）。不动共享常量，在 `.text` 空洞放置私有向量 `[24.0, 24.0, 0.0, 0.0]`，只把这一条 `mulps` 的 `disp32` 指向私有向量 | 共享向量还被别处使用，不能直接改；改后 100% 缩放下行内缩略图为 24px，高 DPI 时按 Arke 原有逻辑等比放大 |
| 2C：表头对齐 | `name_block()` 里缩略图与文件名之间的 gap 由 `mulss xmm0, [共享 12.0]` 计算。放置私有常量 `4.0`，只改这一条 `mulss` 的 `disp32` | 表头“名称”按 `details.rs::name_lead()` 的 `16px 图标 + 12px 间距 = 28px` 起笔；行内改成 `24px 缩略图 + 4px 间距 = 28px`，两者一致。列宽测量按 `16 + 12 = 28px`，也与行内实际占用 `24 + 4 = 28px` 吻合（0.14.2 与 0.14.1 该结构一致，实测可见行首文字与表头对齐） |

### 3.3 0.14.2 地址

| 补丁 | 位置 | RVA（文件偏移） | 原字节 | 新内容 |
| --- | --- | --- | --- | --- |
| 2A | `render_rows` 内 `mov byte ptr [rsp+0x30], 0` 的立即数 | `0x10F8CC5`（`0x10F80C5`） | `00` | `01` |
| 2B | 私有尺寸向量 | `0x2CD9960`（`0x2CD8D60`） | 20 字节 `CC` | 前 16 字节 `[24.0, 24.0, 0.0, 0.0]`（`0000C041 0000C041 00000000 00000000`），后 4 字节留给 2C |
| 2B | 详细信息行闭包内 `mulps xmm3, [rip+disp32]`（指令 `0x10FE12D`）的 disp 字段 | `0x10FE130`（`0x10FD530`） | `6C 9A C8 01`（指向共享 `[16,16,0,0]` @ `0x2D87BA0`） | 指向 `0x2CD9960` |
| 2C | 私有 gap 常量 | `0x2CD9970`（`0x2CD8D70`） | 4 字节 `CC` | `4.0f`（`00 00 80 40`） |
| 2C | `name_block` 内 `mulss xmm0, [rip+disp32]`（指令 `0x10CBCA2`）的 disp 字段 | `0x10CBCA6`（`0x10CB0A6`） | `E6 AE CB 01`（指向共享 `12.0f` @ `0x2D86B90`） | 指向 `0x2CD9970` |

补充结构（0.14.2）：

- `render_rows`：`0x10F8A90–0x10F9473`；`media_for`：`0x10FA200–0x10FB9DC`；`media_for` 在 `render_rows` 内的调用点是 `0x10F8CD0`，调用前 `mov byte ptr [rsp+0x30], 0` 的第 5 字节即 2A 的补丁点。
- 详细信息行闭包：`0x10FD4F0–0x1103F68`，它在 `0x10FE0D8` 调用 `name_block`（`0x10CBB60–0x10CC09F`），随后在 `0x10FE12D` 用 `mulps` 计算出绘制尺寸。
- 100% 缩放下：原 `16 * 100 / 100 = 16px`，补丁后 `24 * 100 / 100 = 24px`；gap 从 `12 * 100 / 100 = 12px` 变成 `4px`。

### 3.4 为什么 0.14.2 上“看起来还是类型图标”其实是误判

0.14.2 移植后最初截图里，行首缩略图只有 24×24 像素，SolidWorks 缩略图又偏灰白，容易和文件类型图标混淆；把截图放大 2 倍后确认：多行实际是装配体或零件实体的缩略图，`.hdr` 才是 HDR 类型图标。实际三阶段在 0.14.2 已全部生效，验证截图见记录。

## 4. 阶段三：右侧预览窗格显示 SolidWorks 大图

### 4.1 问题

`preview::load::load`（0.14.2：`0x1B9ED0–0x1BCE1B`）根据 `FileKind` 分发预览：

```asm
movzx eax, byte ptr [rbp+0x488]   ; kind
dec   eax
cmp   eax, 6
ja    <默认分支>                   ; kind 8..15 无内置预览 -> PreviewData::Nothing
...   ; 跳转表（基址 0x3102630）：1=Image，2/3=Video/Audio，4=Archive，5/6=Code/Text，7=Pdf
```

SolidWorks 的 `.SLDASM/.SLDPRT/.SLDDRW` 在 Arke 里是 `FileKind::Other`（15），因此落入 `ja` 默认分支，右侧预览窗格只显示文件大图标。

### 4.2 改法

Video/Audio 分支（2/3）调用 `shell.video_thumbnail(path, 1600)` 并转成 `PreviewData::Image`；如果没有缩略图会落回 `PreviewData::Nothing`，不会报错。把 `ja` 的目标从原来的默认分支改成紧邻的 Video/Audio 分支：

| 位置 | RVA（文件偏移） | 原字节 | 新字节 | 说明 |
| --- | --- | --- | --- | --- |
| `preview::load::load` 中 `ja`（`0x1BBE31`） | `0x1BBE31`（`0x1BB231`） | `0F 87 E1 EC FF FF`（`ja 0x1BAB18`） | `0F 87 10 00 00 00`（`ja 0x1BBE47`） | 8..15 号 `FileKind` 改走 Video/Audio 分支；`0x1BBE47 - (0x1BBE31 + 6) = 0x10` |

影响范围：

- 图片、视频/音频、压缩包、代码/文本、PDF 等 kind 1..7 仍走原跳转表分支，不受影响；
- Office 等有独立分支的类型不受影响；
- 其它没有系统缩略图的 `Other` 文件（如 `.hdr`）仍会拿不到缩略图并回落 `PreviewData::Nothing`，显示原文件图标；
- 因为 1600px 的 `GetImage` 生成请求同样会被 SolidWorks 提供程序以 `0x8004B200` 拒绝，阶段三依赖阶段一的 `flags=0` 回退；三阶段需一起使用。

## 5. 0.14.1 → 0.14.2 地址对照

| 补丁 | 0.14.1 RVA | 0.14.2 RVA |
| --- | --- | --- |
| 阶段一 `GetImage` 调用 | `0x1FD2523` | `0x2087FB3` |
| 阶段一跳板空洞 | `0x2C7414E` | `0x2CCF10E` |
| 阶段二 A `thumbnails` 标志 | `0x10B42B5` | `0x10F8CC5` |
| 阶段二 B 私有尺寸向量 | `0x2C7BF60` | `0x2CD9960` |
| 阶段二 B `mulps` disp 字段 | `0x10B93A0` | `0x10FE130` |
| 阶段二 C 私有 gap 常量 | `0x2C7BF70` | `0x2CD9970` |
| 阶段二 C `mulss` disp 字段 | `0x107EC16` | `0x10CBCA6` |
| 阶段三 `preview ja` | `0x17E594` | `0x1BBE31` |

跳板代码两版完全相同（46 字节）。0.14.1 与 0.14.2 的官方/补丁版哈希见 [README 的版本表](../README.md#当前支持版本)。

## 6. 验证记录

### 0.14.2（2026-12-23）

- 从官方 Release `v0.14.2` 下载 `arke-0.14.2.exe`，SHA-256 与规格一致：
  `152ECC1B...AB7AA3B3`。
- 用 `tools/arke_custom.py` 从官方原版生成补丁版，输出哈希与规格一致：
  `3126DB94...693FCD4`；`apply --from` 离线测试与 `update --version 0.14.2 --force` 在线测试均通过。
- 打开一个包含 SolidWorks 文件的本地测试目录（具体路径与文件名略）：
  - 大图标视图：SolidWorks 缩略图正常（阶段一）；
  - 详细信息视图：行首显示 24px 真实缩略图，表头“名称”与行内文件名起点对齐（阶段二）；放大截图见 [`row-thumbnails-zoom.png`](screenshots/row-thumbnails-zoom.png)；
  - 选中 `.SLDASM`、`.SLDPRT`：右侧预览窗格显示 1600px 装配体/零件预览图（阶段三）；见 [`details-and-preview.png`](screenshots/details-and-preview.png)；
  - `.hdr` 仍为 HDR 类型图标，无异常。
- 0.14.2 详细信息截图中行首图标实际为各测试文件的 24px 真实缩略图（装配体、框架、零件实体），不是类型图标；截图中的文件名已打码脱敏。

### 0.14.1（历史，2026-12-21～22）

- 阶段一、二、三分别验证并留存截图；`.SLDASM/.SLDPRT/.SLDDRW` 在右侧预览窗格均能显示 1600px 缩略图，行首 24px 缩略图与表头对齐。
- 阶段三截图历史文件：`D:\Program Files\win arkr\patches\stage3-preview-pane.png`（未纳入本仓库，避免旧目录耦合）。

## 7. 已知小限制

- **显示复选框**：若在 Arke 设置里打开 `show_checkboxes`，详细信息行内 `name_block` 统一使用 4px 间距，而表头复选框宽度未同步修改，首列可能比表头靠左约 8px。当前设置 `show_checkboxes=false`，不受影响。若需要，下一步可在 `render_header` 的 `name_lead_width` 中补同样的 8px。
- **版本绑定**：每个规格都绑定官方 exe 的精确 SHA-256 与每个补丁点的原始字节；上游代码/编译器变化导致地址或字节变化时，`apply`/`update` 会拒绝执行，而不会写坏文件。移植步骤见 [porting-guide.md](porting-guide.md)。
- **符号/重打包**：若上游对同一版本重新打包，官方哈希变化后需要重新核对规格；`update` 也会对比 Release `.sha256` 与规格哈希。

## 8. 0.15.2 的移植与差异（2026-12-29）

0.15.2 重写了列表与预览的加载逻辑，0.14.x 的 8 个补丁点大部分失效，最终只用 **2 个操作** 就恢复了两个效果。

### 8.1 为什么 0.14.2 的跳板不够用

0.14.2 的跳板只在 `flags == 8`（`SIIGBF_THUMBNAILONLY`）时回退，因为当时只有图标视图失败。0.15.2 的预览窗格走 `shell_picture → shell.video_thumbnail(path, 1600)`，传的 flags 不是 8，于是：

- 图标视图：因为 flags=8，跳板回退 → 有缩略图；
- 预览窗格：flags≠8，跳板不回退 → `PreviewData::Nothing`，右侧仍是巨型类型图标（用户看到的就是“原版新更新的无法看到图”）。

### 8.2 新跳板：任何失败都回退 flags=0

补丁点（RVA，`.text` 内 RVA − 0xC00 即文件偏移）：

| 项目 | 位置 | 原字节 | 改成 |
| --- | --- | --- | --- |
| 调用点 | `0x22A96C3` | `FF 50 18 85 C0`（`call [rax+0x18]; test eax,eax`） | `E8 rel32` 跳 `0x2F4038E` |
| 跳板 | `0x2F4038E`（50 字节 `0xCC`） | `CC…` | 38 字节跳板 + 12 字节 `0xCC` |

跳板汇编（38 字节）：

```asm
push rcx                     ; 51
mov  r14d, r8d               ; 45 89 c6   保存 flags（仅用于调试/兼容，逻辑上不再判断）
mov  rbx, rdx                ; 48 89 d3   保存 SIZE
call qword ptr [rax+0x18]    ; ff 50 18   第一次 GetImage
test eax, eax                ; 85 c0
jns  short done              ; 79 16      成功就直接返回它的结果
mov  rax, [rdi]              ; 48 8b 07   失败：重新取 IShellItemImageFactory
mov  rcx, [rax]              ; 48 8b 08
mov  rax, [rcx]              ; 48 8b 01
mov  rdx, rbx                ; 48 89 da   同一 SIZE
lea  r9,  [rbp-0x18]         ; 4c 8d 4d e8 同一 HBITMAP* 出参
xor  r8d, r8d                ; 45 31 c0   flags = 0
call qword ptr [rax+0x18]    ; ff 50 18   重试
done:
pop  rcx                     ; 59
ret                          ; c3
```

SolidWorks 的 `IThumbnailProvider` 对“未缓存的 `THUMBNAILONLY` 请求”返回 `0x8004B200`，而 `flags=0` 会退到旧 `IExtractImage` 路径，拿到 1600px 位图；这正是 0.14.2 阶段一/三依赖的同一机制。

### 8.3 阶段三不需要再改

0.15.2 的 `preview::load::load`（`0x4EA840`）已经内置：

```text
… design_file → can_raw_thumbnail → if let Some(p) = handler_picture(...) → match kind …
handler_picture = matches!(kind, Other|Font|Text|Code) && can_handler_thumbnail(entry)
                  && THUMBNAILS.look_up(ext) → windows_picture(...)
windows_picture → shell_picture → shell.video_thumbnail(path, 1600)
```

也就是说，只要 `GetImage` 不再返回失败，`.SLDASM/.SLDPRT/.SLDDRW`（`FileKind::Other`）就会自然走到 `windows_picture`。因此不需要像 0.14.x 那样改 `ja` 分支。

### 8.4 阶段二在 0.15.2 的移植（详细信息行首 24px 缩略图）

**先纠正一个曾经的错误结论**：0.15.2-custom.1 曾判定“0.15.2 行首写死类型图标、无法恢复”。复查源码后确认链路仍在：`render_rows` 的 `images` 会经 `marks.images` → `Decoration::of`（`decor.rs` 370 行）→ `ItemIcon::Own(own.image)` → `visual` 的 `own_visual(...)` 画成真实图片；问题只是 `media_for` 的 `thumbnails` 参数被传成 `false`，于是 `thumb_px = (thumbnails && show_thumbnails).then(...)` 为 `None`，媒体缓存不取缩略图，行首自然退回 `ItemIcon::Type`。

因此 0.15.2 只需两处小改动（0.14.2 的“4px 间距”补丁在 0.15.2 不需要）：

| 补丁 | 位置 | 原字节 | 新内容 | 说明 |
| --- | --- | --- | --- | --- |
| A：打开缩略图 | RVA `0x134280D`（`mov byte ptr [rsp+0x30],0` 的立即数） | `00` | `01` | `render_rows` 调 `media_for(&entries, range, false, cx)` 的 `thumbnails` 变 `true` |
| B1：尺寸常量改私有 24.0 | RVA `0x1342842`（行闭包 `mulss xmm0,[rip+disp32]` 的 disp 字段，指令 `0x134283E`，`instr_end 0x1342846`） | `aa39cc01`（指向共享 `16.0f` @ `0x30061F0`） | 指向 `0x2F481A0` | 该值即行首 `decor.visual(entry, image=Pixels, icon=Pixels, …)` 与 `marks(…, icon, …)` 用的同一结果（编译器 CSE），改一处两者同时变 |
| B2：写入 24.0f | RVA `0x2F481A0`（`.text` 空洞，32 字节 `CC`，16 字节对齐） | 32×`CC` | `0000c041` 后接 `CC` | `0x41C00000 = 24.0f`，只被 B1 引用 |

实测（0.15.2-custom.2，安装版）：详细信息行首 3 个 SLD 文件均为真实缩略图（[`0.15.2-row-thumbnails-zoom.png`](screenshots/0.15.2-row-thumbnails-zoom.png)），右侧预览窗格正常，文件名起点与表头“名称”仍对齐（行首槽位按 `16+12=28px` 布局，24px 图轻微压入间距，不影响对齐）。

定位要点（可复现）：

1. `.text` RVA→文件偏移 = RVA − `0xC00`；
2. 在 `render_rows` 内找 `call media_for`（0.15.2 为 `0x134281B → 0x1343850`），其前 5 条指令即含 `C6 44 24 30 00`；
3. 紧随其后（`media_for` 返回到 `marks` 调用之间）的 `cvtsi2ss xmm0 / mulss 16.0 / divss 100.0 / movss [rsp+0x48],xmm0` 就是行首尺寸（密度 × 16 ÷ 100）；
4. 保留共享 `16.0f` 不动，在 `.text` 空洞放私有 `24.0f`，只改这一条 `mulss` 的 disp32。

### 8.5 定位方法（可复用于下一个版本）

1. 用 `.pdata` 的 `BeginAddress` 建函数索引（`End` 字段有异常值，只用 begin）；
2. 用 0.14.2 的函数指纹（前 ~16–30 条指令签名）在 0.15.2 中匹配得到候选（`render_rows ≈ 0x1342660`、`load ≈ 0x4EA840`）；
3. 反汇编确认调用约定与参数槽位（此处 `media_for` 的 `range` 是 16 字节按值走栈，`thumbnails` 才是 `[rsp+0x30]`）；
4. 用唯一字符串（两个 `ShellEx` 接口 GUID）定位相关函数，例如 `{E357FCCD-A995-4576-B01F-234630154E96}` 在 `.rdata 0x347CF70`；
5. 先在 `cache\test\` 生成测试 exe，用真实目录做 UI 实测，再进规格。

### 8.6 验证记录（0.15.2，2026-12-29）

- 官方包 `arke-0.15.2.exe`（67,464,704 B，SHA-256 `76E37C4E…B2AA03`）与 Release `.sha256` 一致；
- `manage.cmd apply --from cache\0.15.2\arke-0.15.2.exe --out <临时文件>` 输出 `5DD7A2EC…0855826`（0.15.2-custom.2，含行首缩略图 3 个操作），与规格 `patched.sha256` 一致；
- 安装后实测（示例目录，文件名“示例-*.SLDxxx”）：
  - 大图标视图：4 个 SLD 文件均显示真实缩略图（见 [`0.15.2-icons-and-preview.png`](screenshots/0.15.2-icons-and-preview.png)）；
  - 详细信息视图：行首 24px 缩略图为真实实体图/图纸，非类型图标（见 [`0.15.2-details-rows.png`](screenshots/0.15.2-details-rows.png) 与 [`0.15.2-row-thumbnails-zoom.png`](screenshots/0.15.2-row-thumbnails-zoom.png)）；
  - 预览窗格：`.SLDDRW` 显示整张图纸缩略图、`.SLDPRT` 显示零件实体（见 [`0.15.2-preview-pane.png`](screenshots/0.15.2-preview-pane.png)）；
  - `.hdr`：仍为 HDR 类型图标（系统无对应提供程序），符合预期。