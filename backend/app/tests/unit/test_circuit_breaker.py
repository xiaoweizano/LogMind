"""熔断器单元测试。"""

from __future__ import annotations

from app.db.circuit_breaker import CircuitBreaker


def test_breaker_opens_after_failure_and_blocks() -> None:
    breaker = CircuitBreaker(cooldown_seconds=30.0)
    assert breaker.allow()
    breaker.record_failure()
    assert not breaker.allow()  # 冷却期内阻断
    breaker.record_failure()  # 重复失败不延长冷却期
    assert not breaker.allow()


def test_breaker_half_open_after_cooldown() -> None:
    breaker = CircuitBreaker(cooldown_seconds=30.0)
    breaker.record_failure(now=100.0)
    assert not breaker.allow(now=110.0)
    assert breaker.allow(now=130.5)  # 冷却期满放行探测


def test_breaker_success_resets() -> None:
    breaker = CircuitBreaker(cooldown_seconds=30.0)
    breaker.record_failure(now=100.0)
    breaker.record_success()
    assert breaker.allow(now=101.0)  # 成功后关闭
