"""依赖服务熔断器：下游持续不可用时避免每次调用都经历完整超时。

首失败进入 open 状态，cooldown 内所有调用即时失败；冷却期满放行一次
探测调用（half-open）。线程安全够用（GIL 下 list/dict 操作原子性足够，
V1 单机部署）。
"""

from __future__ import annotations

import time


class CircuitBreaker:
    def __init__(self, *, cooldown_seconds: float = 30.0) -> None:
        self.cooldown_seconds = cooldown_seconds
        self._opened_at: float | None = None

    def allow(self, now: float | None = None) -> bool:
        """open 且未过冷却期 → False；否则放行（冷却期满即 half-open 探测）。"""
        if self._opened_at is None:
            return True
        now_t = time.monotonic() if now is None else now
        if now_t - self._opened_at >= self.cooldown_seconds:
            return True
        return False

    def record_failure(self, now: float | None = None) -> None:
        # 已 open 时保持原 opened_at：health check 等探测失败不延长冷却期
        if self._opened_at is None:
            self._opened_at = time.monotonic() if now is None else now

    def record_success(self) -> None:
        self._opened_at = None
