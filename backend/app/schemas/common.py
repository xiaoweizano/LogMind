"""通用分页 schema 与共享类型。所有列表接口必须有上限（CLAUDE.md §4）。"""

from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, StringConstraints

MAX_PAGE_LIMIT = 100

# 企业内网域名（如 @corp.local）对日志平台是合法邮箱，故不用 email-validator
# 的保留域黑名单，仅做结构性校验。
EmailAddress = Annotated[str, StringConstraints(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]{2,}$")]


class Page[ItemT](BaseModel):
    """PEP 695 泛型分页（Python 3.12）。"""

    items: list[ItemT]
    total: int
    limit: int
    offset: int


def clamp_paging(limit: int, offset: int) -> tuple[int, int]:
    return max(1, min(limit, MAX_PAGE_LIMIT)), max(0, offset)
