"""压缩包安全解压（CLAUDE.md §3.3 / SECURITY_DEPLOYMENT.md §1）。

限制：成员数量、解压总量、单成员大小、压缩比；路径规范化防 Zip Slip；
拒绝加密与符号链接成员；GZIP 流式解压防解压炸弹。所有输出写入给定
目标目录内的服务端生成文件名。
"""

from __future__ import annotations

import gzip
import secrets
import shutil
import tarfile
import zipfile
from dataclasses import dataclass
from pathlib import Path

from app.core.errors import AppError, ErrorCode

_SAFE_MEMBER_EXTENSIONS = frozenset(
    {".log", ".txt", ".json", ".jsonl", ".csv", ".out", ".trace", ""}
)


@dataclass
class ExtractedMember:
    path: Path
    size_bytes: int
    member_name: str  # 仅用于展示/日志


class ArchiveUnsafeError(AppError):
    def __init__(self, message: str) -> None:
        super().__init__(ErrorCode.VALIDATION_ERROR, message)


def _safe_member_name(name: str) -> bool:
    """Zip Slip 防护：拒绝绝对路径、盘符、..、反斜杠成员。"""
    if not name:
        return False
    if name.startswith("/") or name.startswith("\\"):
        return False
    if ":" in name:
        return False
    if ".." in Path(name).parts:
        return False
    if name != name.replace("\\", "/"):
        return False
    return True


def extract_zip(
    archive_path: Path,
    target_dir: Path,
    *,
    max_members: int,
    max_total_bytes: int,
    max_member_bytes: int,
    max_ratio: int,
) -> list[ExtractedMember]:
    archive_size = archive_path.stat().st_size
    extracted: list[ExtractedMember] = []
    total_out = 0
    target_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive_path) as zf:
        infos = zf.infolist()
        if len(infos) > max_members:
            raise ArchiveUnsafeError(f"压缩包成员数量超过上限 {max_members}")
        for info in infos:
            if info.is_dir():
                continue
            if not _safe_member_name(info.filename):
                raise ArchiveUnsafeError(f"不安全的压缩包成员路径: {info.filename!r}")
            if (info.flag_bits & 0x1) != 0:
                raise ArchiveUnsafeError("不支持加密的压缩包成员")
            mode = (info.external_attr >> 16) & 0o170000
            if mode == 0o120000:  # symlink
                raise ArchiveUnsafeError("压缩包包含符号链接成员，已拒绝")
            if info.file_size > max_member_bytes:
                raise ArchiveUnsafeError(f"压缩包成员 {info.filename!r} 超过单文件大小上限")
            total_out += info.file_size
            if total_out > max_total_bytes:
                raise ArchiveUnsafeError("压缩包解压总量超过上限")
            if archive_size > 0 and total_out > archive_size * max_ratio:
                raise ArchiveUnsafeError("压缩比异常，疑似 Zip Bomb")
            suffix = Path(info.filename).suffix.lower()
            if suffix not in _SAFE_MEMBER_EXTENSIONS:
                raise ArchiveUnsafeError(f"不支持的成员文件类型: {info.filename!r}")
            out_name = f"{len(extracted):04d}_{secrets.token_hex(8)}{suffix}"
            out_path = target_dir / out_name
            with zf.open(info, "r") as src, open(out_path, "wb") as dst:
                shutil.copyfileobj(src, dst, length=1024 * 1024)
            extracted.append(
                ExtractedMember(
                    path=out_path,
                    size_bytes=out_path.stat().st_size,
                    member_name=info.filename,
                )
            )
    return extracted


def extract_gzip(
    archive_path: Path,
    target_dir: Path,
    *,
    max_total_bytes: int,
    max_ratio: int,
) -> ExtractedMember:
    """流式解压单个 .gz 文件；超限立即中止。"""
    archive_size = archive_path.stat().st_size
    target_dir.mkdir(parents=True, exist_ok=True)
    out_path = target_dir / f"{secrets.token_hex(8)}.out"
    written = 0
    try:
        with gzip.open(archive_path, "rb") as src, open(out_path, "wb") as dst:
            while True:
                chunk = src.read(1024 * 1024)
                if not chunk:
                    break
                written += len(chunk)
                if written > max_total_bytes:
                    raise ArchiveUnsafeError("GZIP 解压总量超过上限")
                if archive_size > 0 and written > archive_size * max_ratio:
                    raise ArchiveUnsafeError("压缩比异常，疑似 GZIP Bomb")
                dst.write(chunk)
    except BaseException:
        out_path.unlink(missing_ok=True)
        raise
    return ExtractedMember(path=out_path, size_bytes=written, member_name=archive_path.name)


def extract_targz(
    archive_path: Path,
    target_dir: Path,
    *,
    max_members: int,
    max_total_bytes: int,
    max_member_bytes: int,
    max_ratio: int,
) -> list[ExtractedMember]:
    """流式解压 .tar.gz / .tgz，限制与 ZIP 相同。"""
    archive_size = archive_path.stat().st_size
    extracted: list[ExtractedMember] = []
    total_out = 0
    target_dir.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive_path, "r:gz") as tf:
        for member in tf:
            if not member.isfile():
                raise ArchiveUnsafeError("压缩包包含非普通文件成员，已拒绝")
            if not _safe_member_name(member.name):
                raise ArchiveUnsafeError(f"不安全的压缩包成员路径: {member.name!r}")
            if member.size > max_member_bytes:
                raise ArchiveUnsafeError(f"压缩包成员 {member.name!r} 超过单文件大小上限")
            total_out += member.size
            if total_out > max_total_bytes:
                raise ArchiveUnsafeError("压缩包解压总量超过上限")
            if archive_size > 0 and total_out > archive_size * max_ratio:
                raise ArchiveUnsafeError("压缩比异常，疑似 Zip Bomb")
            suffix = Path(member.name).suffix.lower()
            if suffix not in _SAFE_MEMBER_EXTENSIONS:
                raise ArchiveUnsafeError(f"不支持的成员文件类型: {member.name!r}")
            out_name = f"{len(extracted):04d}_{secrets.token_hex(8)}{suffix}"
            out_path = target_dir / out_name
            src = tf.extractfile(member)
            if src is None:
                raise ArchiveUnsafeError(f"无法读取成员: {member.name!r}")
            with src, open(out_path, "wb") as dst:
                shutil.copyfileobj(src, dst, length=1024 * 1024)
            extracted.append(
                ExtractedMember(
                    path=out_path, size_bytes=out_path.stat().st_size, member_name=member.name
                )
            )
            if len(extracted) > max_members:
                raise ArchiveUnsafeError(f"压缩包成员数量超过上限 {max_members}")
    return extracted


def detect_archive(filename: str, head: bytes) -> str | None:
    """按文件名与魔数识别压缩类型。"""
    lower = filename.lower()
    if head[:2] == b"\x1f\x8b":
        if lower.endswith((".tar.gz", ".tgz")):
            return "targz"
        return "gzip"
    if head[:4] == b"PK\x03\x04" or lower.endswith(".zip"):
        return "zip"
    return None


def read_head(path: Path, n: int = 8) -> bytes:
    with open(path, "rb") as f:
        return f.read(n)
