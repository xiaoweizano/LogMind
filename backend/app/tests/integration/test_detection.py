"""Phase 7 测试：规则/聚类/统计（单元）+ 检测编排与 API（真 PG 集成）。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi.testclient import TestClient

from app.db.postgres import session_scope
from app.detection.rules import SimpleRule, evaluate_rules
from app.detection.service import analyze_events
from app.detection.statistics import detect_spikes
from app.detection.template_mining import MaskingTemplateClusterer, fingerprint
from app.tests.integration.conftest import auth_post


def _event(i: int, message: str, level: str = "ERROR") -> dict:
    return {
        "event_id": f"ev-{i}",
        "event_time": datetime(2026, 6, 1, 12, 0, tzinfo=UTC) + timedelta(seconds=i),
        "level": level,
        "service": "pay",
        "message": message,
        "exception_type": "java.io.IOException" if "refused" in message else None,
    }


# ---- 单元 ----

def test_rules_level_keyword_exception() -> None:
    rules = [
        SimpleRule("r1", "error", "level", "ERROR", "high"),
        SimpleRule("r2", "timeout", "keyword", "Timeout", "high"),
        SimpleRule("r3", "exc", "exception", "IOException", "medium"),
    ]
    ev = _event(0, "connect Timeout after 3s")
    hits = evaluate_rules(ev, rules)
    assert {h.rule_id for h in hits} == {"r1", "r2"}
    ev2 = _event(1, "plain info", level="INFO")
    ev2["exception_type"] = "java.io.IOException"
    assert {h.rule_id for h in evaluate_rules(ev2, rules)} == {"r3"}


def test_template_clustering_masks_parameters() -> None:
    clusterer = MaskingTemplateClusterer()
    clusterer.add(_event(0, "order A-1001 settled amount=42 from 10.0.0.1"))
    clusterer.add(_event(1, "order A-2002 settled amount=77 from 10.0.0.2"))
    clusterer.add(_event(2, "completely different line"))
    clusters = clusterer.clusters()
    assert len(clusters) == 2
    masked = next(c for c in clusters if "order" in c.template)
    assert "<N>" in masked.template and "<IP>" in masked.template
    assert len(masked.events) == 2
    # 同模板指纹稳定
    assert fingerprint("order A-1001 settled") == fingerprint("order A-2002 settled")


def test_spike_detection_constructed() -> None:
    base = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
    events = []
    n = 0
    # 前 5 分钟每分钟 2 条
    for minute in range(5):
        for _ in range(2):
            events.append(_event(n, f"noise {n}", level="ERROR"))
            events[-1]["event_time"] = base + timedelta(minutes=minute)
            n += 1
    # 第 6 分钟突增 20 条
    for _ in range(20):
        events.append(_event(n, f"burst {n}", level="ERROR"))
        events[-1]["event_time"] = base + timedelta(minutes=5)
        n += 1
    spikes = detect_spikes(events)
    assert len(spikes) >= 1
    assert spikes[-1].count == 20
    assert spikes[-1].ratio >= 3


# ---- 集成（真 PG） ----

def test_analyze_events_persists_groups_and_idempotent(client: TestClient, admin: dict) -> None:
    me = client.get("/api/v1/auth/me").json()
    project_id = UUID(me["memberships"][0]["project_id"])
    events = [
        _event(0, "connect Timeout after 3s"),
        _event(1, "order A-1 settled amount=1"),
        _event(2, "order A-2 settled amount=2", level="WARNING"),
    ]
    with session_scope() as db:
        stats = analyze_events(db, project_id=project_id, source_id=None, events=events)
    assert stats["rule_groups"] >= 1

    listing = client.get(
        f"/api/v1/projects/{project_id}/anomaly-groups"
    ).json()
    assert listing["total"] >= 2

    # 重复导入：不产生新组，计数增加（ACCEPTANCE：重复导入不会无限制造重复异常）
    with session_scope() as db:
        stats2 = analyze_events(db, project_id=project_id, source_id=None, events=events)
    assert stats2["rule_groups"] == stats["rule_groups"]
    listing2 = client.get(f"/api/v1/projects/{project_id}/anomaly-groups").json()
    assert listing2["total"] == listing["total"]


def test_group_status_update_audited(client: TestClient, admin: dict) -> None:
    me = client.get("/api/v1/auth/me").json()
    project_id = me["memberships"][0]["project_id"]
    with session_scope() as db:
        analyze_events(
            db,
            project_id=project_id,
            source_id=None,
            events=[_event(0, "connect Timeout after 3s")],
        )
    groups = client.get(f"/api/v1/projects/{project_id}/anomaly-groups").json()["items"]
    group_id = groups[0]["id"]
    resp = auth_post(
        client, f"/api/v1/anomaly-groups/{group_id}/status", json={"status": "acknowledged"}
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "acknowledged"
    audit = client.get(
        "/api/v1/audit-logs", params={"action": "anomaly_group.status_changed"}
    ).json()
    assert audit["total"] >= 1


def test_incident_correlation_and_ops(client: TestClient, admin: dict) -> None:
    me = client.get("/api/v1/auth/me").json()
    project_id = UUID(me["memberships"][0]["project_id"])
    # 两条规则组在同一时间窗 → 启发式关联成一个 Incident
    events = [
        {**_event(0, "connect Timeout after 3s"), "level": "INFO"},  # keyword 规则命中
        {**_event(1, "Disk full on /var"), "level": "INFO"},         # keyword 规则命中
    ]
    with session_scope() as db:
        analyze_events(db, project_id=project_id, source_id=None, events=events)
    incidents = client.get(f"/api/v1/projects/{project_id}/incidents").json()
    assert incidents["total"] >= 1
    incident = incidents["items"][0]
    assert "推断" in incident["title"]

    related = client.get(f"/api/v1/incidents/{incident['id']}/events").json()
    assert len(related) == 2
    assert related[0]["relation_type"] == "time_window_overlap"
    assert related[0]["confidence_label"] == "low"

    resolved = auth_post(
        client, f"/api/v1/incidents/{incident['id']}/status", json={"status": "resolved"}
    )
    assert resolved.status_code == 200
    assert resolved.json()["status"] == "resolved"
