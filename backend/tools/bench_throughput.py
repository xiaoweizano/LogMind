"""解析流水线吞吐基准（单机可跑；性能验收需专用硬件与 CH 全链路）。

用法：
    uv run python tools/bench_throughput.py --size-mb 50

输出：解析行数/秒（仅 pipeline：解码+切行+多行合并+解析，不含存储写入）。
结果与硬件/数据分布强相关，不得作为无条件性能承诺（ACCEPTANCE §1）。
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.ingestion.pipeline import FileEventPipeline


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="解析流水线吞吐基准")
    parser.add_argument("--size-mb", type=float, default=50)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args(argv)

    with tempfile.TemporaryDirectory() as td:
        sample = Path(td) / "bench.log"
        subprocess.run(
            [sys.executable, "tools/gen_testdata.py", "--size-mb", str(args.size_mb),
             "--output", str(sample), "--seed", str(args.seed)],
            check=True, capture_output=True,
        )
        size = sample.stat().st_size
        pipeline = FileEventPipeline(chunk_size=8 * 1024 * 1024)
        lines = 0
        start = time.perf_counter()
        for _event in pipeline.iter_events(sample):
            lines += 1
        elapsed = time.perf_counter() - start
        rate = lines / elapsed if elapsed else 0
        print(f"file: {size/1024/1024:.1f} MiB, events: {lines}, elapsed: {elapsed:.2f}s")
        print(f"throughput: {rate:,.0f} events/s (pipeline only, single process)")
        print("note: 目标 20,000 行/秒为全链路验收目标（含 CH 写入），需专用硬件实测")
        return 0


if __name__ == "__main__":
    sys.exit(main())
