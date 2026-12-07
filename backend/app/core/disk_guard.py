"""磁盘水位保护（ACCEPTANCE §4：磁盘接近满时停止接收或暂停任务并告警）。"""

from __future__ import annotations

import logging
import shutil
from pathlib import Path

from app.core.errors import AppError, ErrorCode

logger = logging.getLogger(__name__)


def require_free_space(path: Path, *, min_free_bytes: int, incoming_bytes: int = 0) -> None:
    """检查目标磁盘剩余空间；不足（或扣除即将写入量后不足）时抛 503。"""
    try:
        free = shutil.disk_usage(str(path)).free
    except OSError:
        return  # 路径暂不存在时交由后续真实写入报错，避免误判
    if free - incoming_bytes < min_free_bytes:
        logger.warning(
            "disk watermark reached: free=%s incoming=%s threshold=%s",
            free, incoming_bytes, min_free_bytes,
        )
        raise AppError(
            ErrorCode.DEPENDENCY_UNAVAILABLE,
            "服务器磁盘空间不足，已暂停接收新上传，请联系管理员清理",
        )
