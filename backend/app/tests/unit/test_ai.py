"""Phase 8 测试：脱敏语料/schema/证据校验（单元）+ Provider 契约与编排（真 PG）。"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx
import pytest

from app.ai.context_builder import build_evidence_context
from app.ai.orchestrator import check_cloud_allowed
from app.ai.providers import AnthropicProvider, OpenAICompatibleProvider
from app.ai.redaction import RedactionEngine
from app.ai.schemas import parse_model_output, validate_evidence_refs
from app.core.errors import AppError

# ---- 脱敏语料 ----

REDACTION_CORPUS = [
    ("password=Sup3rSecret!", "«PASSWORD#1»"),
    ("api_key: sk-live-abc123", "«API_KEY#1»"),
    ("Authorization: Bearer eyJhbGciOi.e30.sig", "«AUTHORIZATION#1»"),
    ("postgres://admin:s3cret@db:5432/app", "«DB_URL#1»"),
    ("contact alice@corp.local", "«EMAIL#1»"),
    ("call 13812345678 now", "«PHONE#1»"),
]


def test_redaction_corpus() -> None:
    engine = RedactionEngine()
    for original, _ in REDACTION_CORPUS:
        result = engine.redact(f"log line with {original} inside")
        assert original not in result.text
        assert len(result.mapping) >= 1


def test_redaction_consistent_replacement() -> None:
    engine = RedactionEngine()
    r1 = engine.redact("password=Aaa111 password=Aaa111")
    # 同一原值映射到同一占位符
    assert r1.text.count("«PASSWORD#1»") == 2
    r2 = engine.redact("password=Bbb222")
    # 不同原值不同占位符
    assert "«PASSWORD#2»" in r2.text


def test_redaction_policy_version_stable() -> None:
    from app.ai.redaction import REDACTION_POLICY_VERSION

    assert REDACTION_POLICY_VERSION == "1"


# ---- 结构化输出与证据校验 ----

VALID_OUTPUT = """{
  "summary": "数据库连接耗尽",
  "observations": [{"statement": "pool exhausted", "evidence_refs": ["ev-1"]}],
  "hypotheses": [{"statement": "慢查询占用", "confidence": "medium",
                   "reasoning": "超时集中", "evidence_refs": ["ev-1", "ev-fake"]}],
  "alternative_causes": ["网络抖动"],
  "unknowns": ["连接数上限配置"],
  "recommendations": [{"action": "扩容连接池", "reason": "耗尽", "risk": "low"}]
}"""


def test_parse_model_output_valid() -> None:
    result = parse_model_output(VALID_OUTPUT)
    assert result.summary == "数据库连接耗尽"
    assert result.observations[0].evidence_refs == ["ev-1"]


def test_parse_model_output_invalid_json() -> None:
    with pytest.raises(AppError):
        parse_model_output("not json at all")


def test_parse_model_output_bad_confidence_rejected() -> None:
    bad = VALID_OUTPUT.replace('"medium"', '"definitely"')
    with pytest.raises(AppError):
        parse_model_output(bad)


def test_fake_evidence_refs_dropped() -> None:
    result = parse_model_output(VALID_OUTPUT)
    cleaned, dropped = validate_evidence_refs(result, allowed_ids={"ev-1"})
    assert cleaned.hypotheses[0].evidence_refs == ["ev-1"]
    assert dropped == ["ev-fake"]


# ---- 上下文构建 ----

def test_evidence_context_dedupe_budget() -> None:
    events = [
        {"event_id": f"e{i}", "event_time": datetime(2026, 6, 1, tzinfo=UTC),
         "level": "ERROR", "message": "x" * 2000}
        for i in range(50)
    ]
    context = build_evidence_context(events)
    assert len(context.events) <= 30
    assert context.omitted_count > 0
    assert context.omitted_summary


# ---- Provider 契约（httpx MockTransport，无真实网络） ----

def _mock_client(handler: Any) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_anthropic_provider_contract() -> None:
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["headers"] = dict(request.headers)
        captured["body"] = request.read()
        return httpx.Response(200, json={
            "model": "claude-fable-5-1",
            "content": [{"type": "text", "text": '{"summary": "ok"}'}],
            "usage": {"input_tokens": 100, "output_tokens": 50},
        })

    provider = AnthropicProvider(api_key="sk-test", client=_mock_client(handler))
    import asyncio

    resp = asyncio.run(provider.generate(
        messages=[{"role": "user", "content": "hello"}],
        model="claude-fable-5-1", max_tokens=500, timeout_seconds=10,
    ))
    assert "/v1/messages" in captured["url"]
    assert captured["headers"]["x-api-key"] == "sk-test"
    assert resp.token_input == 100 and resp.token_output == 50
    assert resp.text.startswith('{"summary"')


def test_openai_compat_provider_ollama_base_url() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert "/v1/chat/completions" in str(request.url)
        assert "localhost:11434" in str(request.url)
        return httpx.Response(200, json={
            "model": "qwen2.5:14b",
            "choices": [{"message": {"content": '{"summary": "ok"}'}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5},
        })

    provider = OpenAICompatibleProvider(
        base_url="http://localhost:11434", client=_mock_client(handler)
    )
    import asyncio

    resp = asyncio.run(provider.generate(
        messages=[{"role": "user", "content": "hi"}],
        model="qwen2.5:14b", max_tokens=100, timeout_seconds=5,
    ))
    assert resp.token_output == 5


# ---- 三层外发门禁 ----

def test_cloud_gate_blocks_by_default() -> None:
    from types import SimpleNamespace

    from app.core.config import get_settings

    provider = SimpleNamespace(is_local=False, enabled=True)
    project = SimpleNamespace(ai_settings={"cloud_enabled": True})
    settings = get_settings()  # 默认 ai_cloud_enabled=False
    with pytest.raises(AppError) as exc:
        check_cloud_allowed(provider=provider, project=project, settings=settings)
    assert "全局关闭" in exc.value.message


def test_cloud_gate_local_provider_bypasses() -> None:
    from types import SimpleNamespace

    settings = SimpleNamespace(ai_cloud_enabled=False)
    provider = SimpleNamespace(is_local=True, enabled=True)
    project = SimpleNamespace(ai_settings={})
    # 本地 Provider 不受云端开关限制
    check_cloud_allowed(provider=provider, project=project, settings=settings)


def test_cloud_gate_project_policy_off() -> None:
    from types import SimpleNamespace

    settings = SimpleNamespace(ai_cloud_enabled=True)
    provider = SimpleNamespace(is_local=False, enabled=True)
    project = SimpleNamespace(ai_settings={})
    with pytest.raises(AppError) as exc:
        check_cloud_allowed(provider=provider, project=project, settings=settings)
    assert "显式开启" in exc.value.message


# ---- SSRF 防护（API_AI_SPEC.md §4，resolver 注入不触网） ----

from app.ai.ssrf import validate_provider_base_url  # noqa: E402


def _resolver(ips: list[str]):  # type: ignore[no-untyped-def]
    return lambda host: ips


def test_ssrf_cloud_https_public_ip_ok() -> None:
    url = validate_provider_base_url(
        "https://api.anthropic.com",
        is_local=False,
        resolver=_resolver(["93.184.216.34"]),
    )
    assert url == "https://api.anthropic.com"


def test_ssrf_cloud_private_ip_rejected() -> None:
    import pytest

    with pytest.raises(AppError):
        validate_provider_base_url(
            "https://internal.corp/api",
            is_local=False,
            resolver=_resolver(["10.0.0.5"]),
        )


def test_ssrf_cloud_loopback_rejected() -> None:
    import pytest

    with pytest.raises(AppError):
        validate_provider_base_url(
            "https://127.0.0.1:8123",
            is_local=False,
            resolver=_resolver(["127.0.0.1"]),
        )


def test_ssrf_cloud_http_rejected() -> None:
    import pytest

    with pytest.raises(AppError):
        validate_provider_base_url(
            "http://api.anthropic.com",
            is_local=False,
            resolver=_resolver(["93.184.216.34"]),
        )


def test_ssrf_cloud_bad_port_rejected() -> None:
    import pytest

    with pytest.raises(AppError):
        validate_provider_base_url(
            "https://api.anthropic.com:8080",
            is_local=False,
            resolver=_resolver(["93.184.216.34"]),
        )


def test_ssrf_local_allowlisted_ok_and_nonlisted_rejected() -> None:
    url = validate_provider_base_url(
        "http://localhost:11434",
        is_local=True,
    )
    assert "localhost" in url
    import pytest

    with pytest.raises(AppError):
        validate_provider_base_url(
            "http://evil.example:11434",
            is_local=True,
            resolver=_resolver(["1.2.3.4"]),
        )


def test_ssrf_credentials_in_url_rejected() -> None:
    import pytest

    with pytest.raises(AppError):
        validate_provider_base_url(
            "https://user:pass@api.anthropic.com",
            is_local=False,
            resolver=_resolver(["93.184.216.34"]),
        )


# ---- 追问上下文窗口（V1.1） ----


def _fake_analysis(chat_turns: list[dict]) -> object:  # type: ignore[no-untyped-def]
    from types import SimpleNamespace

    return SimpleNamespace(
        result_json={"summary": "根因：连接池耗尽", "redaction_mapping": {"x": "y"}},
        chat_json=chat_turns,
    )


def test_followup_includes_recent_history_only() -> None:
    from app.ai.orchestrator import MAX_FOLLOWUP_HISTORY_TURNS, build_followup_messages

    history = [
        {"question": f"q{i}", "answer": f"a{i}"}
        for i in range(MAX_FOLLOWUP_HISTORY_TURNS + 4)
    ]
    messages = build_followup_messages(_fake_analysis(history), "最新问题")
    contents = [m["content"] for m in messages]
    # 最早的几轮被丢弃，最近一轮保留
    assert "q0" not in contents
    assert f"q{len(history) - 1}" in contents
    # 新问题总在最后，且不被历史挤掉
    assert messages[-1] == {"role": "user", "content": "最新问题"}
    # 系统消息 + 结果摘要在前
    assert messages[0]["role"] == "system"
    assert "之前的分析结果" in messages[1]["content"]


def test_followup_result_summary_truncated_and_redaction_mapping_removed() -> None:
    from types import SimpleNamespace

    from app.ai.orchestrator import MAX_FOLLOWUP_RESULT_CHARS, build_followup_messages

    analysis = SimpleNamespace(
        result_json={"summary": "s" * (MAX_FOLLOWUP_RESULT_CHARS * 2),
                     "redaction_mapping": {"SECRET": "x"}},
        chat_json=[],
    )
    messages = build_followup_messages(analysis, "追问")
    result_msg = messages[1]["content"]
    assert "SECRET" not in result_msg  # 脱敏映射不外发
    assert len(result_msg) < MAX_FOLLOWUP_RESULT_CHARS + 50


def test_followup_long_question_truncated() -> None:
    from app.ai.orchestrator import MAX_FOLLOWUP_QUESTION_CHARS, build_followup_messages

    messages = build_followup_messages(_fake_analysis([]), "x" * 10000)
    assert len(messages[-1]["content"]) == MAX_FOLLOWUP_QUESTION_CHARS
