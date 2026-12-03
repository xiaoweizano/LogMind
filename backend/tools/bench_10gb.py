"""10GB 专项：生成器 + 流水线全量解析实测（不含 CH 写入段）。

采集：总耗时、事件数、吞吐、峰值 RSS（psutil 采样）。
磁盘占用：生成的 10GB 文件保留在指定位置供后续全链路复用。

用法：
    uv run python tools/bench_10gb.py --output F:/testdata/app-10gb.log [--keep]
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path

import psutil

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="10GB 专项：生成 + 流水线解析实测")
    parser.add_argument("--size-gb", type=float, default=10.0)
    parser.add_argument("--output", default="F:/testdata/app-10gb.log")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--keep", action="store_true", help="保留生成的数据文件")
    args = parser.parse_args(argv)

    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)

    # ---- 1. 生成 ----
    print(f"[1/2] generating {args.size_gb} GB -> {out}", file=sys.stderr)
    gen_start = time.perf_counter()
    subprocess.run(
        [sys.executable, "tools/gen_testdata.py", "--size-gb", str(args.size_gb),
         "--output", str(out), "--seed", str(args.seed)],
        check=True,
    )
    gen_elapsed = time.perf_counter() - gen_start
    size_gib = out.stat().st_size / 1024**3
    print(f"[1/2] generated {size_gib:.2f} GiB in {gen_elapsed:.0f}s", file=sys.stderr)

    # ---- 2. 流水线解析 + RSS 采样 ----
    from app.ingestion.pipeline import FileEventPipeline

    proc = psutil.Process()
    pipeline = FileEventPipeline(chunk_size=8 * 1024 * 1024)
    events = 0
    parse_errors = 0
    peak_rss = 0.0
    start = time.perf_counter()
    last_report = start
    for event in pipeline.iter_events(out):
        events += 1
        if event.event.parse_status == "error":
            parse_errors += 1
        if events % 500_000 == 0:
            rss = proc.memory_info().rss / 1024**2
            peak_rss = max(peak_rss, rss)
            now = time.perf_counter()
            if now - last_report >= 30:
                last_report = now
                rate = events / (now - start)
                print(f"  {events:,} events, rss {rss:.0f} MB, {rate:,.0f} ev/s",
                      file=sys.stderr)
    elapsed = time.perf_counter() - start
    peak_rss = max(peak_rss, proc.memory_info().rss / 1024**2)

    print("==== 10GB 专项（流水线段）实测 ====")
    print(f"文件大小: {size_gib:.2f} GiB")
    print(f"生成耗时: {gen_elapsed:.0f}s")
    print(f"事件总数: {events:,}")
    print(f"解析耗时: {elapsed:.0f}s")
    print(f"吞吐: {events / elapsed:,.0f} events/s（流水线单进程，不含 CH 写入）")
    print(f"峰值 RSS: {peak_rss:.0f} MB（目标 ≤1024 MB）")
    print(f"样本: seed={args.seed}（可复现）；文件{'已保留' if args.keep else '保留中'}")

    if not args.keep:
        out.unlink(missing_ok=True)
        print("临时文件已清理（--keep 可保留）", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
