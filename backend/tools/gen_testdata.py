"""可重复大文件测试数据生成器（CLAUDE.md §5 大文件测试）。

用法：
    uv run python tools/gen_testdata.py --size-gb 10 --output F:/testdata/app.log
    uv run python tools/gen_testdata.py --size-mb 200 --output ./sample.log --seed 42

确定性：同 seed 输出逐字节一致（行内容由确定性伪随机序列生成）。
混合格式：JSONL / log4j 文本 / syslog / 堆栈块，可配各格式占比（默认均匀）。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import UTC, datetime, timedelta

LINE_TARGET_BYTES = 140  # 实测平均每主行约 142 字节（含堆栈块摊销），用于估算行数
SERVICES = ["payment", "auth", "order", "gateway", "inventory"]
LEVELS = ["INFO", "INFO", "INFO", "WARN", "ERROR", "DEBUG"]
MESSAGES = [
    "request handled in {ms}ms",
    "connection to db {host} refused, retry {n}",
    "order {order} settled amount={amt}",
    "cache miss key={key}",
    "timeout waiting for upstream {host}",
    "user {user} login from {ip}",
    "disk usage {pct}% on /var/log",
]
EXCEPTIONS = [
    ("java.lang.NullPointerException", "order is null"),
    ("java.net.SocketTimeoutException", "read timed out after 30000ms"),
    ("java.sql.SQLException", "connection pool exhausted"),
]


def build_lines(count: int, seed: int, start_time: datetime) -> list[str]:
    state = seed
    lines: list[str] = []

    def rnd() -> int:
        nonlocal state
        state = (state * 6364136223846793005 + 1442695040888963407) % (2**64)
        return state >> 33

    for i in range(count):
        t = start_time + timedelta(milliseconds=i * 7)
        service = SERVICES[rnd() % len(SERVICES)]
        level = LEVELS[rnd() % len(LEVELS)]
        kind = rnd() % 4
        if kind == 0:
            payload = {
                "timestamp": t.strftime("%Y-%m-%dT%H:%M:%S.") + f"{t.microsecond // 1000:03d}Z",
                "level": level.lower(),
                "service": service,
                "host": f"node{rnd() % 8}",
                "trace_id": f"{rnd():032x}",
                "msg": MESSAGES[rnd() % len(MESSAGES)].format(
                    ms=rnd() % 500, host=f"10.0.{rnd() % 8}.{rnd() % 250}",
                    n=rnd() % 5, order=f"A-{rnd() % 100000}",
                    amt=rnd() % 10000, key=f"k{rnd() % 1000}",
                    user=f"u{rnd() % 5000}", ip=f"192.168.{rnd() % 250}.{rnd() % 250}",
                    pct=rnd() % 100,
                ),
            }
            lines.append(json.dumps(payload, ensure_ascii=False))
        elif kind == 1:
            lines.append(
                f"{t.strftime('%Y-%m-%d %H:%M:%S,%f')[:23]} {level} "
                f"[pool-{rnd() % 16}] c.a.{service.capitalize()}Svc - "
                + MESSAGES[rnd() % len(MESSAGES)].format(
                    ms=rnd() % 500, host=f"10.0.{rnd() % 8}.{rnd() % 250}",
                    n=rnd() % 5, order=f"A-{rnd() % 100000}",
                    amt=rnd() % 10000, key=f"k{rnd() % 1000}",
                    user=f"u{rnd() % 5000}", ip=f"192.168.{rnd() % 250}.{rnd() % 250}",
                    pct=rnd() % 100,
                )
            )
        elif kind == 2:
            lines.append(
                f"<{13 + (rnd() % 4)}>{t.strftime('%b %e %H:%M:%S')} node{rnd() % 8} "
                f"svc[{rnd() % 60000}]: "
                + MESSAGES[rnd() % len(MESSAGES)].format(
                    ms=rnd() % 500, host=f"10.0.{rnd() % 8}.{rnd() % 250}",
                    n=rnd() % 5, order=f"A-{rnd() % 100000}",
                    amt=rnd() % 10000, key=f"k{rnd() % 1000}",
                    user=f"u{rnd() % 5000}", ip=f"192.168.{rnd() % 250}.{rnd() % 250}",
                    pct=rnd() % 100,
                )
            )
        else:
            exc_name, exc_msg = EXCEPTIONS[rnd() % len(EXCEPTIONS)]
            lines.append(
                f"{t.strftime('%Y-%m-%d %H:%M:%S,%f')[:23]} ERROR "
                f"[pool-{rnd() % 16}] c.a.{service.capitalize()}Svc - {exc_msg}"
            )
            lines.append(f"{exc_name}: {exc_msg}")
            lines.append(f"\tat c.a.{service.capitalize()}Svc.handle(Svc.java:{rnd() % 500})")
            lines.append("\tat c.a.Dispatcher.dispatch(Dispatcher.java:88)")
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="LogMind 测试日志生成器（确定性）")
    size_group = parser.add_mutually_exclusive_group(required=True)
    size_group.add_argument("--size-gb", type=float, help="目标大小（GB）")
    size_group.add_argument("--size-mb", type=float, help="目标大小（MB）")
    parser.add_argument("--output", required=True, help="输出文件路径")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args(argv)

    target_bytes = int((args.size_gb or 0) * 1024**3 + (args.size_mb or 0) * 1024**2)
    if target_bytes <= 0:
        parser.error("size must be positive")
    count = max(1, target_bytes // LINE_TARGET_BYTES)
    print(f"generating ~{target_bytes} bytes as {count} lines -> {args.output}", file=sys.stderr)

    # 确定性：固定基准时间，同 seed 输出逐字节一致
    start_time = datetime(2026, 1, 1, tzinfo=UTC)
    hasher = hashlib.sha256()
    written = 0
    batch_lines = 2000
    with open(args.output, "wb") as out:
        emitted = 0
        while emitted < count:
            take = min(batch_lines, count - emitted)
            # count 按"主行"计；堆栈块会额外多 3 行，按字节量收敛即可
            base = start_time + timedelta(seconds=emitted)
            chunk_lines = build_lines(take, args.seed + emitted, base)
            blob = ("\n".join(chunk_lines) + "\n").encode("utf-8")
            out.write(blob)
            hasher.update(blob)
            written += len(blob)
            emitted += take
            if emitted % 200000 < batch_lines:
                print(f"  {written / 1024**3:.2f} GiB written", file=sys.stderr)
    print(f"done: {written} bytes, sha256={hasher.hexdigest()}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
