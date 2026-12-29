#!/usr/bin/env python3
"""Arke 自定义补丁管理器（Windows / Python 3 标准库）。

管理 Arke x64 的二进制补丁（按版本规格执行，各版本包含的操作不同）：
  1. GetImage 回退：IShellItemImageFactory::GetImage 失败时用 flags=0 重试（0.14.x / 0.15.2）；
  2. 详细信息行首缩略图：列表行显示 24px 真实缩略图并与表头对齐（仅 0.14.x）；
  3. 预览窗格大图：右侧预览对 SolidWorks 等 Other 类型显示大缩略图（0.14.x 用分支补丁，0.15.2 由 GetImage 回退直接达成）。

用法：
  python tools/arke_custom.py status
  python tools/arke_custom.py apply --force
  python tools/arke_custom.py restore --version 0.14.2 --force
  python tools/arke_custom.py check-update
  python tools/arke_custom.py update --force
  python tools/arke_custom.py auto-update off --force

也可以直接通过仓库根目录的 manage.ps1 / manage.cmd 调用。
"""
from __future__ import annotations

import argparse
import csv
import ctypes
import hashlib
import io
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
SPECS_DIR = REPO_ROOT / "specs"
BACKUPS_DIR = REPO_ROOT / "backups"
CACHE_DIR = REPO_ROOT / "cache"
UPSTREAM_REPO = "Koimsurai/Arke"
API_BASE = f"https://api.github.com/repos/{UPSTREAM_REPO}"
USER_AGENT = "arke-custom-manager/1.0"


class CliError(RuntimeError):
    """可以友好展示给用户的错误。"""


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------

def parse_int(value: Any) -> int:
    if isinstance(value, int):
        return value
    return int(str(value), 0)


def hexbytes(value: str) -> bytes:
    return bytes.fromhex("".join(value.split()))


def sha256_bytes(data: bytes | bytearray) -> str:
    return hashlib.sha256(data).hexdigest().upper()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest().upper()


def timestamp() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")


def safe_label(text: str) -> str:
    cleaned = re.sub(r"[^0-9A-Za-z._-]+", "-", text).strip("-")
    return cleaned or "unknown"


def version_key(version: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", version)[:4])


def format_version(version: str) -> str:
    return version[1:] if version.lower().startswith("v") else version


def get_file_version(path: Path) -> str:
    """读取 PE 的 ProductVersion，失败时返回空字符串。"""
    try:
        from ctypes import wintypes

        version = ctypes.WinDLL("version", use_last_error=True)
        fname = str(path)
        size = version.GetFileVersionInfoSizeW(fname, None)
        if not size:
            return ""
        buf = ctypes.create_string_buffer(size)
        if not version.GetFileVersionInfoW(fname, 0, size, buf):
            return ""

        class VS_FIXEDFILEINFO(ctypes.Structure):
            _fields_ = [
                ("dwSignature", wintypes.DWORD),
                ("dwStrucVersion", wintypes.DWORD),
                ("dwFileVersionMS", wintypes.DWORD),
                ("dwFileVersionLS", wintypes.DWORD),
                ("dwProductVersionMS", wintypes.DWORD),
                ("dwProductVersionLS", wintypes.DWORD),
                ("dwFileFlagsMask", wintypes.DWORD),
                ("dwFileFlags", wintypes.DWORD),
                ("dwFileOS", wintypes.DWORD),
                ("dwFileType", wintypes.DWORD),
                ("dwFileSubtype", wintypes.DWORD),
                ("dwFileDateMS", wintypes.DWORD),
                ("dwFileDateLS", wintypes.DWORD),
            ]

        ptr = ctypes.c_void_p()
        length = wintypes.UINT()
        if not version.VerQueryValueW(
            buf, "\\", ctypes.byref(ptr), ctypes.byref(length)
        ):
            return ""
        info = ctypes.cast(ptr, ctypes.POINTER(VS_FIXEDFILEINFO)).contents
        ms, ls = info.dwProductVersionMS, info.dwProductVersionLS
        parts = [ms >> 16, ms & 0xFFFF, ls >> 16, ls & 0xFFFF]
        if parts[-1] == 0:
            parts = parts[:3]
        return ".".join(str(p) for p in parts)
    except Exception:
        return ""


# ---------------------------------------------------------------------------
# 路径与规格
# ---------------------------------------------------------------------------

def default_install_dir() -> Path:
    env = os.environ.get("ARKE_DIR")
    if env:
        return Path(env)
    sibling = REPO_ROOT.parent
    if (sibling / "arke.exe").is_file():
        return sibling
    fallback = Path(r"D:\Program Files\win arkr")
    if (fallback / "arke.exe").is_file():
        return fallback
    raise CliError(
        "无法自动定位 Arke 安装目录。请用 --install-dir 指定，或设置环境变量 ARKE_DIR。"
    )


def resolve_exe(args: argparse.Namespace) -> Path:
    if getattr(args, "exe", None):
        return Path(args.exe).expanduser().resolve()
    if getattr(args, "install_dir", None):
        return Path(args.install_dir).expanduser().resolve() / "arke.exe"
    return default_install_dir() / "arke.exe"


def load_specs() -> dict[str, dict[str, Any]]:
    specs: dict[str, dict[str, Any]] = {}
    if not SPECS_DIR.is_dir():
        return specs
    for path in sorted(SPECS_DIR.glob("*.json")):
        try:
            spec = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise CliError(f"规格文件解析失败：{path}：{exc}") from exc
        if not spec.get("version") or not spec.get("operations"):
            raise CliError(f"规格文件缺少 version 或 operations：{path}")
        spec["_path"] = str(path)
        specs[spec["version"]] = spec
    return specs


def spec_matching_hash(
    specs: dict[str, dict[str, Any]], sha: str, field: str
) -> tuple[str, dict[str, Any]] | tuple[None, None]:
    for version, spec in specs.items():
        if spec.get(field, {}).get("sha256", "").upper() == sha.upper():
            return version, spec
    return None, None


# ---------------------------------------------------------------------------
# 二进制补丁
# ---------------------------------------------------------------------------

def rva_to_offset(spec: dict[str, Any], rva: int) -> int:
    text_rva = parse_int(spec["pe"]["text_rva"])
    text_raw = parse_int(spec["pe"]["text_raw"])
    if rva < text_rva:
        raise CliError(f"补丁地址 {rva:#x} 不在 .text 节内，拒绝处理。")
    return text_raw + (rva - text_rva)


def patch_bytes(source: bytes, spec: dict[str, Any], verify_result: bool = True) -> bytes:
    """严格校验原始哈希与每个补丁点的原字节，然后生成补丁后的 exe。"""
    version = spec["version"]
    expected_source = spec["source"]["sha256"].upper()
    actual_source = sha256_bytes(source)
    if actual_source != expected_source:
        raise CliError(
            f"输入文件不是 {version} 官方原版 exe（SHA-256 {actual_source}，期望 {expected_source}），拒绝打补丁。"
        )
    if "size" in spec["source"] and len(source) != int(spec["source"]["size"]):
        raise CliError(
            f"官方原版大小不符：{len(source)} 字节，期望 {spec['source']['size']} 字节。"
        )

    data = bytearray(source)
    for op in spec["operations"]:
        op_id = op.get("id", "?")
        label = op.get("label", op_id)
        at_rva = parse_int(op["at"])
        at = rva_to_offset(spec, at_rva)
        expect = hexbytes(op["expect"])
        actual = bytes(data[at : at + len(expect)])
        if actual != expect:
            raise CliError(
                f"补丁点校验失败 [{op_id}] {label}（RVA {at_rva:#x}）："
                f"期望 {expect.hex()}，实际 {actual.hex()}。"
            )
        kind = op["kind"]
        if kind == "write":
            new = hexbytes(op["data"])
            if len(new) > len(expect):
                raise CliError(f"补丁点 [{op_id}] 写入长度超过校验长度。")
            data[at : at + len(new)] = new
        elif kind == "rel32_call":
            target = parse_int(op["target"])
            rel = target - (at_rva + 5)
            if not -(1 << 31) <= rel < (1 << 31):
                raise CliError(f"补丁点 [{op_id}] 跳转超出 rel32 范围。")
            data[at : at + 5] = b"\xE8" + struct.pack("<i", rel)
        elif kind == "rel32_disp":
            instr_end = parse_int(op["instr_end"])
            target = parse_int(op["target"])
            rel = target - instr_end
            if not -(1 << 31) <= rel < (1 << 31):
                raise CliError(f"补丁点 [{op_id}] RIP 相对偏移超出 rel32 范围。")
            data[at : at + 4] = struct.pack("<i", rel)
        else:
            raise CliError(f"未知补丁类型 [{op_id}]：{kind}")

    if verify_result:
        expected_patched = spec["patched"]["sha256"].upper()
        actual_patched = sha256_bytes(data)
        if actual_patched != expected_patched:
            raise CliError(
                f"补丁结果哈希不匹配：实际 {actual_patched}，期望 {expected_patched}。"
                "已中止，未写入目标文件。"
            )
    if verify_result and "size" in spec["patched"] and len(data) != int(spec["patched"]["size"]):
        raise CliError("补丁结果大小不符，已中止。")
    return bytes(data)


# ---------------------------------------------------------------------------
# 进程、备份与写入
# ---------------------------------------------------------------------------

def running_arke_pids() -> list[int]:
    try:
        out = subprocess.check_output(
            ["tasklist", "/FI", "IMAGENAME eq arke.exe", "/FO", "CSV", "/NH"],
            text=True,
            errors="replace",
            stderr=subprocess.DEVNULL,
        )
    except Exception:
        return []
    pids: list[int] = []
    for row in csv.reader(io.StringIO(out)):
        if len(row) >= 2 and row[0].strip('"').lower() == "arke.exe" and row[1].isdigit():
            pids.append(int(row[1]))
    return pids


def stop_arke(timeout: float = 8.0) -> None:
    pids = running_arke_pids()
    for pid in pids:
        finished = False
        if sys.platform == "win32":
            try:
                kernel32 = ctypes.windll.kernel32
                handle = kernel32.OpenProcess(1, False, pid)  # PROCESS_TERMINATE
                if handle:
                    kernel32.TerminateProcess(handle, 1)
                    kernel32.CloseHandle(handle)
                    finished = True
            except Exception:
                finished = False
        if not finished:
            subprocess.run(
                ["taskkill", "/F", "/PID", str(pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not running_arke_pids():
            return
        time.sleep(0.25)
    raise CliError("无法结束 Arke 进程，请手动退出后重试。")


def ensure_arke_stopped(force: bool) -> None:
    pids = running_arke_pids()
    if not pids:
        return
    if not force:
        raise CliError(
            f"检测到 Arke 正在运行（PID: {', '.join(map(str, pids))}）。"
            "请先退出 Arke，或添加 --force 让脚本结束进程。"
        )
    print(f"正在结束 Arke 进程（PID: {', '.join(map(str, pids))}）...")
    stop_arke()


def write_bytes_atomic(dest: Path, data: bytes) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    temp = dest.with_name(f"{dest.name}.tmp-{os.getpid()}")
    try:
        with open(temp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp, dest)
    except PermissionError as exc:
        try:
            temp.unlink(missing_ok=True)
        except Exception:
            pass
        raise CliError(f"无法写入 {dest}（文件可能被占用或权限不足）：{exc}") from exc
    except Exception:
        try:
            temp.unlink(missing_ok=True)
        except Exception:
            pass
        raise


def backup_file(src: Path, label: str) -> Path:
    """把 src 备份到 backups/<label>/arke.exe（同哈希已存在则复用）。"""
    if not src.is_file():
        raise CliError(f"备份源不存在：{src}")
    folder = BACKUPS_DIR / safe_label(label)
    folder.mkdir(parents=True, exist_ok=True)
    src_hash = sha256_file(src)
    dest = folder / "arke.exe"
    if dest.exists():
        if sha256_file(dest) == src_hash:
            return dest
        dest = folder / f"arke-{src_hash[:12].lower()}.exe"
        if dest.exists():
            return dest
    shutil.copy2(src, dest)
    if sha256_file(dest) != src_hash:
        raise CliError(f"备份校验失败：{dest}")
    return dest


def backup_bytes(data: bytes, label: str) -> Path:
    folder = BACKUPS_DIR / safe_label(label)
    folder.mkdir(parents=True, exist_ok=True)
    digest = sha256_bytes(data)
    dest = folder / "arke.exe"
    if dest.exists() and sha256_file(dest) == digest:
        return dest
    if dest.exists():
        dest = folder / f"arke-{digest[:12].lower()}.exe"
        if dest.exists() and sha256_file(dest) == digest:
            return dest
    dest.write_bytes(data)
    if sha256_file(dest) != digest:
        raise CliError(f"备份校验失败：{dest}")
    return dest


# ---------------------------------------------------------------------------
# 自动更新设置
# ---------------------------------------------------------------------------

def settings_path() -> Path:
    appdata = os.environ.get("APPDATA")
    if not appdata:
        raise CliError("找不到 APPDATA 环境变量，无法定位 Arke 设置。")
    path = Path(appdata) / "Arke" / "settings.json"
    if not path.is_file():
        raise CliError(f"未找到 Arke 设置文件：{path}")
    return path


def read_settings() -> dict[str, Any]:
    path = settings_path()
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception as exc:
        raise CliError(f"无法读取 Arke 设置文件：{exc}") from exc


def auto_update_enabled() -> bool | None:
    try:
        value = read_settings().get("update_auto")
    except CliError:
        return None
    return value if isinstance(value, bool) else None


def set_auto_update(enabled: bool, force: bool) -> None:
    path = settings_path()
    settings = read_settings()
    current = settings.get("update_auto")
    if isinstance(current, bool) and current == enabled:
        print(f"Arke 设置 update_auto 已经是 {str(enabled).lower()}，无需修改。")
        return
    ensure_arke_stopped(force)
    backup_dir = BACKUPS_DIR / "settings"
    backup_dir.mkdir(parents=True, exist_ok=True)
    backup_path = backup_dir / f"settings-before-auto-update-{timestamp()}.json"
    shutil.copy2(path, backup_path)
    settings["update_auto"] = enabled
    text = json.dumps(settings, ensure_ascii=False, indent=2) + "\n"
    temp = path.with_name(f"{path.name}.tmp-{os.getpid()}")
    try:
        temp.write_text(text, encoding="utf-8")
        os.replace(temp, path)
    except Exception as exc:
        try:
            temp.unlink(missing_ok=True)
        except Exception:
            pass
        raise CliError(f"无法写入 Arke 设置：{exc}") from exc
    print(f"已把 Arke 的 update_auto 设为 {str(enabled).lower()}。")
    print(f"原设置已备份到：{backup_path}")
    if not enabled:
        print("以后请用本工具检查/安装更新，Arke 内置自动更新不会再静默覆盖补丁版。")


# ---------------------------------------------------------------------------
# 状态
# ---------------------------------------------------------------------------

def describe_installed(
    exe: Path, specs: dict[str, dict[str, Any]]
) -> tuple[str, str, str | None, dict[str, Any] | None]:
    """返回 (状态代码, 中文描述, 版本, 规格)。"""
    if not exe.is_file():
        return "missing", "文件不存在", None, None
    digest = sha256_file(exe)
    version, spec = spec_matching_hash(specs, digest, "patched")
    if spec is not None:
        return "patched", f"{version} 补丁版（规格内补丁全部已应用）", version, spec
    version, spec = spec_matching_hash(specs, digest, "source")
    if spec is not None:
        return "official", f"{version} 官方原版（未打补丁）", version, spec
    return "unknown", "未识别版本（可能是官方新版、其它版本或已修改文件）", None, None


def cmd_status(args: argparse.Namespace) -> int:
    exe = resolve_exe(args)
    specs = load_specs()
    print(f"Arke 路径    : {exe}")
    if not exe.is_file():
        print("状态         : 文件不存在")
        return 1
    digest = sha256_file(exe)
    state, desc, version, _spec = describe_installed(exe, specs)
    file_ver = get_file_version(exe)
    print(f"文件大小     : {exe.stat().st_size} 字节")
    print(f"SHA-256      : {digest}")
    if file_ver:
        print(f"文件版本     : {file_ver}")
    print(f"状态         : {desc}")
    pids = running_arke_pids()
    print(f"进程         : 正在运行（PID: {', '.join(map(str, pids))}）" if pids else "进程         : 未运行")
    auto = auto_update_enabled()
    if auto is None:
        print("内置自动更新 : 未读取到设置")
    else:
        print(f"内置自动更新 : {'开启（可能在后台覆盖补丁版）' if auto else '已关闭'}")
    supported = ", ".join(sorted(specs, key=version_key))
    print(f"支持的补丁版 : {supported or '无'}")
    if state == "unknown":
        print("提示         : 若这是 Arke 刚自动更新的新版本，请先查看 docs/porting-guide.md 移植补丁。")
    return 0


# ---------------------------------------------------------------------------
# apply / restore
# ---------------------------------------------------------------------------

def cmd_apply(args: argparse.Namespace) -> int:
    specs = load_specs()
    installed = resolve_exe(args)

    if args.out:
        source = Path(args.src).expanduser().resolve() if args.src else installed
        if not source.is_file():
            raise CliError(f"输入文件不存在：{source}")
        source_data = source.read_bytes()
        source_sha = sha256_bytes(source_data)
        version, spec = spec_matching_hash(specs, source_sha, "source")
        if spec is None:
            patched_version, _ = spec_matching_hash(specs, source_sha, "patched")
            if patched_version:
                raise CliError(f"{source} 已经是 {patched_version} 补丁版，无需再次打补丁。")
            raise CliError(
                f"没有与输入文件 SHA-256 {source_sha} 匹配的官方规格。"
                f"当前支持：{', '.join(sorted(specs, key=version_key))}"
            )
        patched = patch_bytes(
            source_data, spec, verify_result=not getattr(args, "ignore_result_hash", False)
        )
        out = Path(args.out).expanduser().resolve()
        write_bytes_atomic(out, patched)
        if getattr(args, "ignore_result_hash", False):
            print("警告：已跳过输出哈希校验（仅用于移植新版本时生成测试文件）。")
        print(f"已生成补丁版：{out}")
        print(f"版本：{version}")
        print(f"SHA-256：{sha256_bytes(patched)}")
        return 0

    target = installed
    source = Path(args.src).expanduser().resolve() if args.src else target
    if not source.is_file():
        raise CliError(f"输入文件不存在：{source}")
    source_data = source.read_bytes()
    source_sha = sha256_bytes(source_data)
    patched_version, _ = spec_matching_hash(specs, source_sha, "patched")
    if patched_version:
        print(f"输入文件已经是 {patched_version} 补丁版，无需重复打补丁。")
        return 0
    version, spec = spec_matching_hash(specs, source_sha, "source")
    if spec is None:
        raise CliError(
            f"没有与输入文件 SHA-256 {source_sha} 匹配的官方规格。"
            f"当前支持：{', '.join(sorted(specs, key=version_key))}。"
            "如果这是 Arke 新版，请先按 docs/porting-guide.md 添加规格。"
        )
    patched = patch_bytes(source_data, spec)

    if target.is_file():
        current_sha = sha256_file(target)
        if current_sha == sha256_bytes(patched):
            print(f"当前安装已是 {version} 补丁版，无需重复操作。")
            return 0
    ensure_arke_stopped(args.force)
    if target.is_file():
        backup_file(target, f"before-apply-{timestamp()}")
    backup_bytes(source_data, f"official-{version}")
    write_bytes_atomic(target, patched)
    after = sha256_file(target)
    if after != spec["patched"]["sha256"].upper():
        raise CliError("写入后校验失败，请立即使用 restore 恢复备份。")
    print(f"已应用 {version} 补丁：{target}")
    print(f"SHA-256：{after}")
    print(f"官方原版备份：{BACKUPS_DIR / ('official-' + safe_label(version)) / 'arke.exe'}")
    return 0


def find_backup_for_version(install_dir: Path, version: str, specs: dict[str, dict[str, Any]]) -> Path:
    spec = specs.get(version)
    expected = spec["source"]["sha256"].upper() if spec else None
    candidates = [
        BACKUPS_DIR / f"official-{safe_label(version)}" / "arke.exe",
        install_dir / f"backup-{version}" / "install" / "arke.exe",
        install_dir / f"backup-{version}" / "arke.exe",
    ]
    for cand in candidates:
        if cand.is_file():
            if expected and sha256_file(cand) != expected:
                continue
            return cand
    raise CliError(
        f"没有找到 {version} 的官方原版备份。可尝试 --list 查看现有备份，或用 --file 指定文件。"
    )


def cmd_restore(args: argparse.Namespace) -> int:
    specs = load_specs()
    installed = resolve_exe(args)

    if args.list:
        print(f"备份目录：{BACKUPS_DIR}")
        if not BACKUPS_DIR.is_dir():
            print("（暂无备份）")
            return 0
        found = False
        for entry in sorted(BACKUPS_DIR.iterdir()):
            exe = entry / "arke.exe"
            if entry.is_dir() and exe.is_file():
                found = True
                digest = sha256_file(exe)
                ver, sp = spec_matching_hash(specs, digest, "source")
                pver, psp = spec_matching_hash(specs, digest, "patched")
                if sp is not None:
                    desc = f"{ver} 官方原版"
                elif psp is not None:
                    desc = f"{pver} 补丁版"
                else:
                    desc = "未识别版本"
                print(f"  {entry.name:<42} {exe.stat().st_size:>10}  {digest}  {desc}")
        if not found:
            print("（暂无 exe 备份）")
        return 0

    if args.file:
        source = Path(args.file).expanduser().resolve()
        if not source.is_file():
            raise CliError(f"备份文件不存在：{source}")
        label = source.name
    elif args.version:
        version = format_version(args.version)
        source = find_backup_for_version(installed.parent, version, specs)
        label = version
    else:
        raise CliError("请指定 --version <版本> 或 --file <路径>；用 --list 查看现有备份。")

    ensure_arke_stopped(args.force)
    if installed.is_file():
        backup_file(installed, f"before-restore-{timestamp()}")
    data = source.read_bytes()
    if not data.startswith(b"MZ"):
        raise CliError(f"所选文件不是有效的 Windows exe：{source}")
    write_bytes_atomic(installed, data)
    print(f"已恢复：{installed}")
    print(f"来源：{source}")
    print(f"SHA-256：{sha256_bytes(data)}")
    state, desc, _v, _s = describe_installed(installed, specs)
    print(f"当前状态：{desc}")
    return 0


# ---------------------------------------------------------------------------
# GitHub Release / 更新
# ---------------------------------------------------------------------------

def github_request(url: str, timeout: int = 30) -> Any:
    headers = {"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"}
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise CliError("未找到指定的 GitHub Release（HTTP 404）。") from exc
        if exc.code in (403, 429):
            raise CliError(
                f"GitHub API 访问受限（HTTP {exc.code}，可能是限流）。"
                "稍后重试，或设置环境变量 GITHUB_TOKEN。"
            ) from exc
        raise CliError(f"GitHub API 请求失败：HTTP {exc.code} {exc.reason}") from exc
    except Exception as exc:
        raise CliError(f"无法访问 GitHub API：{exc}") from exc


def fetch_release(version: str = "latest") -> dict[str, Any]:
    if version.lower() == "latest":
        release = github_request(f"{API_BASE}/releases/latest")
    else:
        ver = format_version(version)
        last_error: CliError | None = None
        release = None
        for tag in (f"v{ver}", ver):
            try:
                release = github_request(f"{API_BASE}/releases/tags/{tag}")
                break
            except CliError as exc:
                last_error = exc
        if release is None:
            raise last_error or CliError(f"未找到 {ver} 的 Release。")
    tag = str(release.get("tag_name", ""))
    ver = format_version(tag)
    if not re.fullmatch(r"\d+(?:\.\d+)+", ver):
        raise CliError(f"无法从 Release 标签解析版本号：{tag!r}")
    release["_version"] = ver
    return release


def find_asset(release: dict[str, Any], name: str) -> dict[str, Any] | None:
    for asset in release.get("assets", []):
        if asset.get("name") == name:
            return asset
    return None


def fetch_text(url: str, timeout: int = 30) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    last_exc: Exception | None = None
    for attempt in range(1, 4):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read().decode("utf-8", errors="replace")
        except Exception as exc:
            last_exc = exc
            if attempt < 3:
                time.sleep(1.5 * attempt)
    raise CliError(f"下载文本失败：{url}：{last_exc}")


def download_file(url: str, dest: Path, expected_sha: str | None = None) -> str:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.is_file():
        digest = sha256_file(dest)
        if expected_sha is None or digest == expected_sha.upper():
            print(f"使用缓存：{dest}")
            return digest
        print(f"缓存哈希不匹配，重新下载：{dest}")
    part = dest.with_name(dest.name + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    last_exc: Exception | None = None
    for attempt in range(1, 4):
        print(f"下载中（第 {attempt}/3 次）：{url}")
        try:
            with urllib.request.urlopen(req, timeout=120) as resp, open(part, "wb") as f:
                total = int(resp.headers.get("Content-Length") or 0)
                done = 0
                last_print = time.time()
                while True:
                    chunk = resp.read(1024 * 1024)
                    if not chunk:
                        break
                    f.write(chunk)
                    done += len(chunk)
                    if time.time() - last_print > 2:
                        if total:
                            print(f"  已下载 {done / 1048576:.1f} / {total / 1048576:.1f} MB")
                        else:
                            print(f"  已下载 {done / 1048576:.1f} MB")
                        last_print = time.time()
            break
        except Exception as exc:
            last_exc = exc
            try:
                part.unlink(missing_ok=True)
            except Exception:
                pass
            if attempt < 3:
                time.sleep(2 * attempt)
    else:
        raise CliError(f"下载失败：{url}：{last_exc}")
    digest = sha256_file(part)
    if expected_sha and digest != expected_sha.upper():
        try:
            part.unlink(missing_ok=True)
        except Exception:
            pass
        raise CliError(
            f"下载文件哈希不匹配：实际 {digest}，期望 {expected_sha.upper()}。"
        )
    os.replace(part, dest)
    print(f"下载完成：{dest}（{digest}）")
    return digest


def release_checksum(release: dict[str, Any], asset_name: str) -> str | None:
    sha_asset = find_asset(release, f"{asset_name}.sha256")
    if not sha_asset:
        return None
    text = fetch_text(sha_asset["browser_download_url"])
    match = re.search(r"\b([0-9a-fA-F]{64})\b", text)
    return match.group(1).upper() if match else None


def cmd_check_update(args: argparse.Namespace) -> int:
    specs = load_specs()
    exe = resolve_exe(args)
    release = fetch_release("latest")
    latest = release["_version"]
    latest_assets = {a.get("name") for a in release.get("assets", [])}
    x64_asset = f"arke-{latest}.exe"
    print(f"最新 Release : v{latest}（{release.get('published_at', '未知时间')}）")
    print(f"x64 便携包   : {x64_asset if x64_asset in latest_assets else '未找到（发布结构可能变化）'}")
    if exe.is_file():
        state, desc, installed_version, _ = describe_installed(exe, specs)
        print(f"当前安装     : {desc}")
        if state == "patched" and installed_version == latest:
            print("更新建议     : 已是最新版本的补丁版，无需更新。")
            return 0
    if latest in specs:
        print(f"补丁支持     : 已支持 {latest}，可运行 update --force 自动更新并打补丁。")
    else:
        print(
            f"补丁支持     : 尚未支持 {latest}。"
            "为避免丢失 SolidWorks 增强，默认不会自动覆盖；可先按 docs/porting-guide.md 移植规格。"
        )
    return 0


def cmd_update(args: argparse.Namespace) -> int:
    specs = load_specs()
    exe = resolve_exe(args)
    release = fetch_release(args.version)
    version = release["_version"]
    spec = specs.get(version)
    if spec is None and not args.allow_unsupported:
        raise CliError(
            f"Arke {version} 尚无补丁规格（specs/{version}.json）。"
            "为避免更新后丢失 SolidWorks 缩略图增强，默认不安装该版本。"
            "如确认要先用官方版，可追加 --allow-unsupported；"
            "要保留增强，请按 docs/porting-guide.md 移植并提交 specs 后再更新。"
        )

    if not args.dry_run and exe.is_file():
        state, desc, installed_version, _ = describe_installed(exe, specs)
        if state == "patched" and installed_version == version:
            print(f"当前安装已经是 {version} 补丁版（{sha256_file(exe)}），无需更新。")
            return 0

    asset_name = spec["asset_name"] if spec else f"arke-{version}.exe"
    asset = find_asset(release, asset_name)
    if asset is None and spec is None:
        asset = find_asset(release, "arke.exe")
        if asset is not None:
            asset_name = "arke.exe"
    if asset is None:
        raise CliError(f"Release v{version} 中没有找到 {asset_name}（x64 便携版）。")

    try:
        checksum = release_checksum(release, asset_name)
    except CliError as exc:
        if spec is None:
            raise
        print(f"提示：无法读取 Release 的 .sha256 文件（{exc}），将按补丁规格固定的官方哈希校验。")
        checksum = None
    expected_source = spec["source"]["sha256"].upper() if spec else checksum
    if spec and checksum and checksum != expected_source:
        raise CliError(
            f"Release 校验和（{checksum}）与补丁规格记录的官方哈希（{expected_source}）不一致。"
            "上游可能重新打包了该版本，请先核对后再移植/更新。"
        )
    if not expected_source:
        raise CliError("Release 未提供校验和，且没有补丁规格可参考，拒绝自动下载。")

    cache_dir = CACHE_DIR / safe_label(version)
    official_path = cache_dir / asset_name
    download_file(asset["browser_download_url"], official_path, expected_source)
    official_data = official_path.read_bytes()
    if spec is None:
        output_data = official_data
        output_sha = sha256_bytes(output_data)
        print(f"警告：{version} 未受补丁支持，将安装官方原版（SolidWorks 增强暂不可用）。")
    else:
        output_data = patch_bytes(official_data, spec)
        output_sha = sha256_bytes(output_data)
        print(f"已在本地生成 {version} 补丁版，SHA-256：{output_sha}")

    if args.dry_run:
        test_path = cache_dir / f"arke-patched-{version}-test.exe"
        test_path.write_bytes(output_data)
        print(f"试运行完成，未改动安装目录。测试文件：{test_path}")
        return 0

    if exe.is_file() and sha256_file(exe) == output_sha:
        print(f"当前安装已经是该版本（{output_sha}），无需更新。")
        return 0

    ensure_arke_stopped(args.force)
    current_state = "unknown"
    if exe.is_file():
        current_state, current_desc, _v, _s = describe_installed(exe, specs)
        b = backup_file(exe, f"before-update-{current_state}-{timestamp()}")
        print(f"当前版本已备份：{b}（{current_desc}）")
    backup_bytes(official_data, f"official-{version}")
    write_bytes_atomic(exe, output_data)
    after = sha256_file(exe)
    if after != output_sha:
        raise CliError("更新后校验失败，请立即运行 restore --list 并恢复备份。")
    print(f"更新完成：{exe}")
    print(f"版本：{version}（{'补丁版' if spec else '官方原版'}）")
    print(f"SHA-256：{after}")
    print("现在可以启动 Arke。")
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def add_path_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--exe",
        help="arke.exe 完整路径（默认自动定位仓库旁边的 arke.exe）",
    )
    parser.add_argument(
        "--install-dir",
        help="Arke 安装目录（默认同上；也可用环境变量 ARKE_DIR）",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="manage",
        description="Arke 自定义补丁 / 更新 / 回退管理器",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("status", help="查看安装状态、版本、哈希、进程与自动更新开关")
    add_path_args(p)
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("apply", help="给官方版 arke.exe 套用该版本规格里的补丁")
    add_path_args(p)
    p.add_argument("--from", dest="src", help="从指定官方 exe 读取（默认读取当前安装的 arke.exe）")
    p.add_argument("--out", help="只输出到指定文件，不替换安装目录（用于测试/移植）")
    p.add_argument(
        "--ignore-result-hash",
        action="store_true",
        help="仅用于移植新版本：以 --out 输出时跳过输出哈希校验，并打印实际 SHA-256",
    )
    p.add_argument("--force", action="store_true", help="Arke 正在运行时自动结束进程")
    p.set_defaults(func=cmd_apply)

    p = sub.add_parser("restore", help="从备份恢复官方版或旧补丁版")
    add_path_args(p)
    p.add_argument("--version", help="恢复该版本的官方原版备份")
    p.add_argument("--file", help="从任意备份文件恢复")
    p.add_argument("--list", action="store_true", help="列出仓库 backups/ 下的 exe 备份")
    p.add_argument("--force", action="store_true", help="Arke 正在运行时自动结束进程")
    p.set_defaults(func=cmd_restore)

    p = sub.add_parser("check-update", help="检查 GitHub 上的最新官方 Release 与补丁支持情况")
    add_path_args(p)
    p.set_defaults(func=cmd_check_update)

    p = sub.add_parser("update", help="下载官方最新版，校验后套用补丁并安装")
    add_path_args(p)
    p.add_argument("--version", default="latest", help="目标版本（默认 latest）")
    p.add_argument("--dry-run", action="store_true", help="只下载并生成补丁测试文件，不替换安装")
    p.add_argument("--allow-unsupported", action="store_true", help="没有补丁规格时也安装官方新版（会暂时失去增强）")
    p.add_argument("--force", action="store_true", help="Arke 正在运行时自动结束进程")
    p.set_defaults(func=cmd_update)

    p = sub.add_parser("auto-update", help="切换 Arke 内置自动更新（off/on）")
    add_path_args(p)
    p.add_argument("state", choices=["off", "on"], help="off=关闭内置自动更新，on=开启")
    p.add_argument("--force", action="store_true", help="Arke 正在运行时自动结束进程")
    p.set_defaults(func=lambda a: set_auto_update(a.state == "on", a.force) or 0)

    return parser


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        result = args.func(args)
        return int(result) if result is not None else 0
    except CliError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("已取消。", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())