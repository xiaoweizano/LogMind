"""导出工具的公共部分：CSV 公式注入防护与流式写出辅助。

日志内容属不可信输入，任何以 = + - @ 制表符 回车 开头的单元格在导出时
必须加单引号前缀，避免被 Excel/LibreOffice 当作公式执行
（SECURITY_DEPLOYMENT.md；报告与检索导出共用同一套规则）。
"""

from __future__ import annotations

import csv
import io
from collections.abc import Iterable
from typing import Any

_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def csv_safe(value: object) -> str:
    """CSV 公式注入防护：危险前缀单元格加单引号前缀。"""
    text = "" if value is None else str(value)
    if text.startswith(_FORMULA_PREFIXES):
        return "'" + text
    return text


def csv_header_line(columns: Iterable[str]) -> str:
    """表头行（同样做公式防护，列名为服务端常量，这里统一处理以防未来变成动态）。"""
    buffer = io.StringIO()
    csv.writer(buffer, lineterminator="\n").writerow([csv_safe(c) for c in columns])
    return buffer.getvalue()


def csv_row_line(row: Iterable[Any]) -> str:
    buffer = io.StringIO()
    csv.writer(buffer, lineterminator="\n").writerow([csv_safe(v) for v in row])
    return buffer.getvalue()
