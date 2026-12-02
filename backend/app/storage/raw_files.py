"""原始文件存储：服务端生成随机路径，禁止用户输入进入路径（DATA_MODEL.md §1）。

目录布局：{data_dir}/raw/{project_id}/{file_id}/{random_hex}
暂存布局：{data_dir}/staging/{upload_id}/part_{n}
"""

from __future__ import annotations

import os
import secrets
from pathlib import Path


class RawFileStore:
    def __init__(self, base_dir: Path) -> None:
        self.base_dir = base_dir
        self.raw_dir = base_dir / "raw"
        self.staging_dir = base_dir / "staging"
        self.reports_dir = base_dir / "reports"
        self.temp_dir = base_dir / "temp"

    def ensure_layout(self) -> None:
        for d in (self.raw_dir, self.staging_dir, self.reports_dir, self.temp_dir):
            d.mkdir(parents=True, exist_ok=True)

    def _contained(self, path: Path, parent: Path) -> Path:
        """防符号链接/相对路径逃逸：解析后必须仍在 parent 内。"""
        resolved_parent = parent.resolve()
        resolved = path.resolve()
        if resolved != resolved_parent and resolved_parent not in resolved.parents:
            raise ValueError(f"path escapes storage root: {path}")
        return resolved

    def project_raw_dir(self, project_id: str, file_id: str, *, create: bool = True) -> Path:
        path = self.raw_dir / project_id / file_id
        if create:
            path.mkdir(parents=True, exist_ok=True)
        return self._contained(path, self.raw_dir)

    def new_raw_path(self, project_id: str, file_id: str) -> Path:
        directory = self.project_raw_dir(project_id, file_id)
        return self._contained(directory / f"{secrets.token_hex(16)}", directory)

    def upload_session_dir(self, upload_id: str, *, create: bool = True) -> Path:
        path = self.staging_dir / upload_id
        if create:
            path.mkdir(parents=True, exist_ok=True)
        return self._contained(path, self.staging_dir)

    def part_path(self, upload_id: str, part_number: int) -> Path:
        return self._contained(
            self.upload_session_dir(upload_id) / f"part_{part_number}",
            self.upload_session_dir(upload_id, create=False),
        )

    def remove_upload_session(self, upload_id: str) -> None:
        import shutil

        session_dir = self.upload_session_dir(upload_id, create=False)
        if session_dir.exists():
            shutil.rmtree(session_dir, ignore_errors=True)

    def move_into_store(self, source: Path, project_id: str, file_id: str) -> Path:
        """将暂存文件移动进原始存储（同盘 rename，原子）。"""
        target = self.new_raw_path(project_id, file_id)
        os.replace(source, target)
        return target

    def delete_file(self, storage_key: str) -> None:
        path = self._contained(self.base_dir / storage_key, self.base_dir)
        if path.exists():
            path.unlink()


def sanitize_display_name(name: str, max_length: int = 255) -> str:
    """原始文件名仅作展示：去掉路径分隔与控制字符，限长。"""
    cleaned = name.replace("\\", "/").split("/")[-1]
    cleaned = "".join(ch for ch in cleaned if ch.isprintable())
    return cleaned[:max_length] or "unnamed"
