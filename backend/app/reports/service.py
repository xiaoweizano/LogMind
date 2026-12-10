"""报告服务：数据快照 → 多格式渲染（HTML/PDF/JSON/CSV）→ 随机文件名存储。

数据快照来自 LogStore 聚合；PDF（WeasyPrint）需要容器内 pango 系统库，
导入失败时明确报错而非静默降级（PRODUCT_SPEC §5.8）。
"""

from __future__ import annotations

import json
import secrets
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from app.core.errors import AppError, ErrorCode

SUPPORTED_FORMATS = ("html", "pdf", "json", "csv")


@dataclass
class ReportSnapshot:
    project_id: str
    window_start: str
    window_end: str
    generated_at: str
    totals: dict[str, int]
    trend: list[dict[str, Any]]
    top_anomalies: list[dict[str, Any]]


def render_report_files(
    snapshot: ReportSnapshot, target_dir: Path, formats: list[str]
) -> dict[str, str]:
    """渲染为请求格式；返回 {fmt: storage_key(相对 target_dir 的路径)}。"""
    target_dir.mkdir(parents=True, exist_ok=True)
    out: dict[str, str] = {}
    for fmt in formats:
        if fmt not in SUPPORTED_FORMATS:
            raise AppError(ErrorCode.VALIDATION_ERROR, f"不支持的报告格式: {fmt}")
        name = f"{secrets.token_hex(12)}.{fmt}"
        path = target_dir / name
        if fmt == "json":
            path.write_text(
                json.dumps(asdict(snapshot), ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        elif fmt == "csv":
            path.write_text(_render_csv(snapshot), encoding="utf-8")
        elif fmt == "html":
            path.write_text(_render_html(snapshot), encoding="utf-8")
        elif fmt == "pdf":
            _render_pdf(_render_html(snapshot), path)
        out[fmt] = f"{target_dir.name}/{name}"
    return out


_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def csv_safe(value: object) -> str:
    """CSV 公式注入防护：以 = + - @ 制表符 回车开头的单元格加单引号前缀，
    避免在 Excel/LibreOffice 打开报告时被当作公式执行（日志内容属不可信输入）。"""
    text = "" if value is None else str(value)
    if text.startswith(_FORMULA_PREFIXES):
        return "'" + text
    return text


def _render_csv(snapshot: ReportSnapshot) -> str:
    import csv as csv_mod
    import io as io_mod

    buffer = io_mod.StringIO()
    writer = csv_mod.writer(buffer, lineterminator="\n")
    writer.writerow(["section", "key", "value"])
    for key, value in snapshot.totals.items():
        writer.writerow(["totals", csv_safe(key), csv_safe(value)])
    for row in snapshot.trend:
        writer.writerow(["trend", csv_safe(row.get("bucket", "")), csv_safe(row.get("count", 0))])
    for row in snapshot.top_anomalies:
        writer.writerow(
            ["anomaly", csv_safe(row.get("title", "")), csv_safe(row.get("occurrence_count", 0))]
        )
    return buffer.getvalue()


def _brand_mark_svg() -> str:
    """报告页头内嵌的品牌标记（与前端 public/brand-mark.svg 同源）。

    内联而非外链：报告 HTML 以 file/blob 打开或离线分发时仍能显示，
    且不引入额外静态依赖（PRODUCT_SPEC §5.8 报告可独立归档）。
    """
    return (
        '<svg viewBox="0 0 64 64" width="36" height="36" aria-hidden="true">'
        '<circle cx="31" cy="33" r="25" fill="none" stroke="#C9FBE7" stroke-width="2.6"'
        ' stroke-linecap="round" stroke-dasharray="80 20" pathLength="100"/>'
        '<circle cx="31" cy="33" r="17.6" fill="none" stroke="#137E5F" stroke-width="5.2"'
        ' stroke-linecap="round" stroke-dasharray="73 27" pathLength="100"/>'
        '<circle cx="31" cy="33" r="10.2" fill="none" stroke="#0C2544" stroke-width="5.6"'
        ' stroke-linecap="round" stroke-dasharray="71 29" pathLength="100"/>'
        '<path d="M50.4 4.6c.9 4.6 2.6 6.6 7.4 7.6-4.8 1-6.5 3-7.4 7.6'
        '-.9-4.6-2.6-6.6-7.4-7.6 4.8-1 6.5-3 7.4-7.6Z" fill="#1FA97D"/>'
        "</svg>"
    )


def _render_html(snapshot: ReportSnapshot) -> str:
    rows = "".join(
        f"<tr><td>{k}</td><td>{v}</td></tr>" for k, v in snapshot.totals.items()
    )
    trend_rows = "".join(
        f"<tr><td>{r.get('bucket', '')}</td><td>{r.get('count', 0)}</td></tr>"
        for r in snapshot.trend
    )
    anomaly_rows = "".join(
        f"<tr><td>{a.get('title', '')}</td><td>{a.get('severity', '')}</td>"
        f"<td>{a.get('occurrence_count', 0)}</td></tr>"
        for a in snapshot.top_anomalies
    )
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>LogMind 报告 {snapshot.window_start} ~ {snapshot.window_end}</title>
<style>body{{font-family:sans-serif;margin:24px;color:#1f2937}}
table{{border-collapse:collapse}}td,th{{border:1px solid #ccc;padding:4px 10px}}
h2{{margin-top:24px}}
.report-brand{{display:flex;align-items:center;gap:10px;border-bottom:2px solid #0F7156;
padding-bottom:12px}}.report-brand h1{{margin:0;font-size:22px;color:#0F7156}}
.report-sub{{margin:2px 0 0;font-size:12px;color:#6b7280}}</style></head>
<body>
<div class="report-brand">{_brand_mark_svg()}
<div><h1>LogMind 分析报告</h1><p class="report-sub">智能日志分析平台</p></div>
</div>
<p>项目 {snapshot.project_id} · 窗口 {snapshot.window_start} ~ {snapshot.window_end}
· 生成于 {snapshot.generated_at}</p>
<h2>统计</h2><table><tr><th>指标</th><th>值</th></tr>{rows}</table>
<h2>趋势</h2><table><tr><th>时间桶</th><th>事件数</th></tr>{trend_rows}</table>
<h2>主要异常组</h2><table><tr><th>标题</th><th>严重级</th><th>次数</th></tr>{anomaly_rows}</table>
<p style="color:#888">事实与推断均来自确定性规则/统计检测；异常关联为启发式结果。</p>
</body></html>"""


def _render_pdf(html: str, path: Path) -> None:
    try:
        from weasyprint import HTML  # 延迟导入：容器外缺 pango 时明确报错

        HTML(string=html).write_pdf(str(path))
    except OSError as exc:  # Windows 开发机通常缺 GTK 运行库
        raise AppError(
            ErrorCode.DEPENDENCY_UNAVAILABLE,
            "PDF 渲染需要 pango/cairo 系统库（容器镜像已内置）；"
            f"当前环境不可用：{exc}",
        ) from exc


def load_snapshot_file(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def safe_join(base: Path, relative: str) -> Path:
    """防路径穿越：resolved 必须仍位于 base 之内（is_relative_to 前缀检查，
    平台语义一致，比 resolve().parents 判断更可靠——CI Linux 实测抓到过）。"""
    resolved = (base / relative).resolve()
    if not resolved.is_relative_to(base.resolve()):
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "Requested resource was not found")
    return resolved
