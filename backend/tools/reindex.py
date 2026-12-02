"""索引重建工具：从 ClickHouse 全量重建 OpenSearch 索引（可重复、按时间窗迭代）。

用法：
    uv run python tools/reindex.py --project <uuid> --from 2026-01-01 --to 2026-12-31
"""

from __future__ import annotations

import argparse
import sys
from datetime import UTC, datetime

from app.search.query import ParsedQuery
from app.storage.clickhouse_logs import ClickHouseLogStore, SearchParams
from app.storage.opensearch_index import OpenSearchIndexer, ensure_template


def reindex(project_id: str, time_start: datetime, time_end: datetime,
            batch_size: int = 2000) -> int:
    ensure_template()
    store = ClickHouseLogStore()
    indexer = OpenSearchIndexer()
    cursor = None
    total = 0
    while True:
        result = store.search(
            SearchParams(
                project_id=project_id,
                time_start=time_start,
                time_end=time_end,
                filters={},
                parsed=ParsedQuery(),
                cursor=cursor,
                limit=batch_size,
            )
        )
        if not result.events:
            break
        indexer.write(result.events, batch_seq=total)
        total += len(result.events)
        print(f"  indexed {total} events", file=sys.stderr)
        if result.next_cursor is None:
            break
        cursor = result.next_cursor
    print(f"reindex done: {total} events", file=sys.stderr)
    return total


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="从 ClickHouse 重建 OpenSearch 索引")
    parser.add_argument("--project", required=True)
    parser.add_argument("--from", dest="time_from", required=True)
    parser.add_argument("--to", dest="time_to", required=True)
    parser.add_argument("--batch-size", type=int, default=2000)
    args = parser.parse_args(argv)
    time_start = datetime.fromisoformat(args.time_from).replace(tzinfo=UTC)
    time_end = datetime.fromisoformat(args.time_to).replace(tzinfo=UTC)
    reindex(args.project, time_start, time_end, args.batch_size)
    return 0


if __name__ == "__main__":
    sys.exit(main())
