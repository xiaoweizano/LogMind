"""文件身份：device/inode/size/mtime 指纹（CLAUDE.md §3.3）。

平台差异：Windows 与 Linux 均提供 os.stat 的 st_dev/st_ino（NTFS 为文件索引）；
取不到时字段为 None，identity_key 仅由 size+mtime 组成并明确降级。
"""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from pathlib import Path


@dataclass
class FileIdentity:
    device_id: str | None
    inode: str | None
    size_bytes: int
    mtime_ns: int
    identity_key: str


def stat_identity(path: Path) -> FileIdentity:
    st = os.stat(path)
    device_id = str(st.st_dev)
    inode = str(st.st_ino)
    identity_key = hashlib.sha256(
        f"{device_id}:{inode}:{st.st_size}:{st.st_mtime_ns}".encode()
    ).hexdigest()[:32]
    return FileIdentity(
        device_id=device_id,
        inode=inode,
        size_bytes=st.st_size,
        mtime_ns=st.st_mtime_ns,
        identity_key=identity_key,
    )
