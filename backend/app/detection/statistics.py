"""统计异常：滑动窗口突增检测（构造场景可验证，PRODUCT_SPEC §5.5）。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

_WINDOW_SECONDS = 60


@dataclass
class SpikeWindow:
    bucket_start: datetime
    count: int
    baseline_mean: float
    ratio: float


def bucket_counts(
    events: list[dict], *, bucket_seconds: int = _WINDOW_SECONDS
) -> list[tuple[datetime, int]]:
    """按时间桶统计（要求事件含 event_time datetime）。"""
    buckets: dict[datetime, int] = {}
    for event in events:
        event_time = event.get("event_time")
        if not isinstance(event_time, datetime):
            continue
        ts = event_time.replace(tzinfo=None) if event_time.tzinfo else event_time
        epoch = int(ts.timestamp()) // bucket_seconds * bucket_seconds
        key = datetime.fromtimestamp(epoch, tz=event_time.tzinfo)
        buckets[key] = buckets.get(key, 0) + 1
    return sorted(buckets.items())


def detect_spikes(
    events: list[dict],
    *,
    min_baseline: int = 3,
    spike_ratio: float = 3.0,
    window: timedelta = timedelta(minutes=10),
) -> list[SpikeWindow]:
    """突增：当前桶计数 ≥ min_baseline 且 ≥ 之前窗口均值的 spike_ratio 倍。

    返回按时间排序的突增桶（含基线均值与倍率，作为检测证据）。
    """
    counts = bucket_counts(events)
    if len(counts) < 2:
        return []
    spikes: list[SpikeWindow] = []
    for idx, (bucket_start, count) in enumerate(counts):
        cutoff = bucket_start - window
        history = [c for t, c in counts[:idx] if t >= cutoff]
        if not history:
            continue
        mean = sum(history) / len(history)
        if count >= min_baseline and count >= mean * spike_ratio:
            spikes.append(
                SpikeWindow(
                    bucket_start=bucket_start,
                    count=count,
                    baseline_mean=round(mean, 2),
                    ratio=round(count / mean, 2) if mean else 0.0,
                )
            )
    return spikes
