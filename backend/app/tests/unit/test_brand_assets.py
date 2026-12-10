"""品牌一致性测试：issuer 页面/报告与前端品牌资产保持同一视觉标识。

不依赖数据库与外部服务；校验报告 HTML 内嵌标记与前端 public/ 资产的关键要素，
避免后续页面改版时出现"两套 Logo"。
"""

from __future__ import annotations

from pathlib import Path

from app.reports.service import ReportSnapshot, _brand_mark_svg, _render_html

FRONTEND_PUBLIC = Path(__file__).resolve().parents[4] / "frontend" / "public"


def test_report_html_embeds_brand_mark() -> None:
    snapshot = ReportSnapshot(
        project_id="p-1",
        window_start="2026-06-01T00:00:00Z",
        window_end="2026-06-02T00:00:00Z",
        generated_at="2026-06-02T00:00:00Z",
        totals={"total": 10},
        trend=[],
        top_anomalies=[],
    )
    html = _render_html(snapshot)
    assert "report-brand" in html
    assert "<svg" in html  # 内联标记，离线打开报告也能显示
    assert "#0F7156" in html  # 品牌主色
    assert "LogMind 分析报告" in html


def test_brand_mark_uses_brand_palette() -> None:
    svg = _brand_mark_svg()
    for color in ("#C9FBE7", "#137E5F", "#0C2544"):
        assert color in svg


def test_frontend_ships_brand_assets() -> None:
    expected = [
        "favicon.ico",
        "favicon.svg",
        "favicon-16.png",
        "favicon-32.png",
        "apple-touch-icon.png",
        "brand-mark.svg",
        "site.webmanifest",
        "icons/icon-192.png",
        "icons/icon-512.png",
        "icons/maskable-512.png",
    ]
    missing = [name for name in expected if not (FRONTEND_PUBLIC / name).is_file()]
    assert missing == []
    index_html = FRONTEND_PUBLIC.parent / "index.html"
    assert 'rel="manifest"' in index_html.read_text(encoding="utf-8")
