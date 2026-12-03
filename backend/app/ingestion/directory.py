"""目录持续采集（PRODUCT_SPEC §4.2 / ARCHITECTURE.md §6）。

- 只允许扫描管理员 allowlist 登记的根目录（路径解析后前缀校验）。
- 文件身份 = device/inode/size/mtime 指纹；身份变化 → generation+1 并重置 offset。
- copy-truncate：同 inode 但 size < 已消费 offset → 视为轮转（generation+1）。
- 只消费完整行：offset 推进到最后一个 \n 之后（可恢复、不重复）。
- 事件写入走注入的 sink（worker 用 CH sink；测试用 Fake），位置字段即文件绝对
  偏移（byte_start/byte_end 对应原始文件）。
"""

from __future__ import annotations

import fnmatch
import logging
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ingestion.batching import EventsSink, make_event_id
from app.ingestion.file_identity import stat_identity
from app.models import CollectionOffset, DataSource, LogFile
from app.models.enums import DataSourceType, FileStatus
from app.normalization.line_splitter import RawLine
from app.normalization.multiline import MultilineAssembler
from app.parsers.registry import ParserRegistry

logger = logging.getLogger(__name__)


class PathNotAllowedError(Exception):
    pass


def assert_path_allowed(path: Path, allowlist: list[str]) -> Path:
    """解析后路径必须位于某个 allowlist 根之内；返回解析后的绝对路径。"""
    resolved = path.resolve()
    for root in allowlist:
        root_resolved = Path(root).resolve()
        if resolved == root_resolved or root_resolved in resolved.parents:
            return resolved
    raise PathNotAllowedError(f"路径不在管理员 allowlist 内: {path}")


@dataclass
class CollectionResult:
    file_name: str
    generation: int
    events_emitted: int
    new_offset: int
    rotated: bool = False


def _match(name: str, pattern: str) -> bool:
    return fnmatch.fnmatch(name, pattern or "*")


class DirectoryCollector:
    """单数据源的增量采集器。事件构造回调由调用方提供（写 CH + 位置字段）。"""

    def __init__(
        self,
        db: Session,
        *,
        source: DataSource,
        sink: EventsSink,
        allowlist: list[str],
    ) -> None:
        self._db = db
        self._source = source
        self._sink = sink
        self._allowlist = allowlist

    def collect(self) -> list[CollectionResult]:
        import json

        config_raw = self._source.config_json or "{}"
        config = json.loads(str(config_raw))
        root = Path(config.get("path", ""))
        pattern = config.get("pattern", "*.log")
        resolved = assert_path_allowed(root, self._allowlist)
        results: list[CollectionResult] = []
        if not resolved.is_dir():
            logger.warning("collect: root missing %s", resolved)
            return results
        for entry in sorted(resolved.iterdir()):
            if not entry.is_file() or not _match(entry.name, pattern):
                continue
            try:
                results.append(self._collect_file(entry))
            except Exception:
                logger.exception("collect failed for %s", entry)
        return results

    def _collect_file(self, path: Path) -> CollectionResult:
        identity = stat_identity(path)
        # 轮转判定用稳定标识（device:inode），不含 size/mtime（每次追加都会变化）
        stable_key = f"{identity.device_id}:{identity.inode}"
        state = self._db.execute(
            select(CollectionOffset).where(
                CollectionOffset.source_id == self._source.id,
                CollectionOffset.file_name == path.name,
            )
        ).scalar_one_or_none()

        generation = 0
        offset = 0
        rotated = False
        if state is not None:
            same_file = state.identity_key == stable_key
            shrank = identity.size_bytes < state.offset  # copy-truncate / 截断
            if same_file and not shrank:
                generation = state.generation
                offset = state.offset
            else:
                # inode 变化（rename 轮转重建）或 size 回退（copy-truncate）：新代次重读
                generation = state.generation + 1
                offset = 0
                rotated = True

        log_file = self._ensure_log_file(path.name, stable_key, generation)
        events, new_offset = self._read_new_lines(path, offset, generation, log_file)
        self._upsert_state(path.name, generation, stable_key, new_offset)
        return CollectionResult(
            file_name=path.name,
            generation=generation,
            events_emitted=events,
            new_offset=new_offset,
            rotated=rotated,
        )

    def _ensure_log_file(
        self, file_name: str, identity_key: str, generation: int
    ) -> LogFile:
        import hashlib

        from app.models import FileGeneration

        log_file = self._db.execute(
            select(LogFile).where(
                LogFile.source_id == self._source.id,
                LogFile.original_name == file_name,
            )
        ).scalars().first()
        if log_file is None:
            log_file = LogFile(
                project_id=self._source.project_id,
                source_id=self._source.id,
                original_name=file_name,
                storage_key=f"collected://{self._source.id}/{file_name}",
                size_bytes=0,
                sha256=hashlib.sha256(identity_key.encode()).hexdigest(),
                status=FileStatus.READY,  # 采集文件持续追加，不做 importing→ready 流转
                created_by=self._source.created_by,
            )
            self._db.add(log_file)
            self._db.flush()
        existing_gen = self._db.execute(
            select(FileGeneration).where(
                FileGeneration.log_file_id == log_file.id,
                FileGeneration.generation == generation,
            )
        ).scalar_one_or_none()
        if existing_gen is None:
            self._db.add(
                FileGeneration(
                    log_file_id=log_file.id,
                    identity_key=identity_key,
                    device_id=None,
                    inode=None,
                    size_bytes=0,
                    mtime_ns=0,
                    generation=generation,
                    status="active",
                )
            )
            self._db.flush()
        return log_file

    def _read_new_lines(
        self, path: Path, offset: int, generation: int, log_file: LogFile
    ) -> tuple[int, int]:
        """读取 offset 之后的完整行；只推进到最后一个换行符。

        同一批读取内的多行堆栈合并为一个事件（跨批次的堆栈续接列为 V1.1）。
        """
        import time
        from datetime import UTC, datetime

        size = path.stat().st_size
        if size <= offset:
            return 0, offset
        emitted = 0
        consumed_to = offset  # 只推进到最后一条已发出行的行尾（含换行）
        with open(path, "rb") as f:
            f.seek(offset)
            data = f.read()
        last_newline = data.rfind(b"\n")
        if last_newline < 0:
            return 0, offset  # 没有完整行
        complete = data[: last_newline + 1]  # 含终结符，最后一行可完整发出
        base = offset
        cursor = 0
        ingest_time = datetime.now(UTC)
        batch_rows: list[dict] = []
        registry = ParserRegistry()
        assembler = MultilineAssembler()

        def emit_block(block_lines: list[RawLine]) -> None:
            nonlocal emitted
            if not block_lines:
                return
            b_start = block_lines[0].byte_start
            b_end = block_lines[-1].byte_end
            text = "\n".join(line.text for line in block_lines)
            parsed = registry.parse(text)
            event_id = make_event_id(
                source_id=str(self._source.id),
                file_generation=str(generation),
                byte_start=b_start,
                byte_end=b_end,
                parser_version="1",
            )
            batch_rows.append(
                {
                    "event_id": event_id,
                    "project_id": str(log_file.project_id),
                    "source_id": str(self._source.id),
                    "file_id": str(log_file.id),
                    "file_generation": str(generation),
                    "byte_start": b_start,
                    "byte_end": b_end,
                    "line_start": block_lines[0].line_no,
                    "line_end": block_lines[-1].line_no,
                    "event_time": parsed.event_time or ingest_time,
                    "ingest_time": ingest_time,
                    "level": parsed.level,
                    "service": parsed.service or "",
                    "host": parsed.host or "",
                    "logger": parsed.logger or "",
                    "thread": parsed.thread or "",
                    "process_id": parsed.process_id or "",
                    "trace_id": parsed.trace_id or "",
                    "span_id": parsed.span_id or "",
                    "message": parsed.message[:65536],
                    "exception_type": parsed.exception_type or "",
                    "exception_text": parsed.exception_text or "",
                    "parser_name": parsed.parser_name,
                    "parser_version": parsed.parser_version,
                    "parse_status": parsed.parse_status,
                    "raw_preview": text[:512],
                    "attributes": {"collector": "directory"},
                }
            )
            emitted += 1

        while cursor <= len(complete):
            idx = complete.find(b"\n", cursor)
            if idx < 0:
                break
            raw = complete[cursor:idx]
            byte_start = base + cursor
            byte_end = base + idx
            cursor = idx + 1
            consumed_to = byte_end + 1
            text = raw.decode("utf-8", errors="replace").rstrip("\r")
            if not text.strip():
                continue
            raw_line = RawLine(
                line_no=0,
                byte_start=byte_start,
                byte_end=byte_end,
                text=text,
                truncated=False,
                raw_bytes=raw,
            )
            for done in assembler.add(raw_line):
                emit_block(done.lines)

        for done in assembler.flush():
            emit_block(done.lines)
        if batch_rows:
            self._sink.write(batch_rows, batch_seq=int(time.time()))
        return emitted, consumed_to


    def _upsert_state(
        self, file_name: str, generation: int, identity_key: str, offset: int
    ) -> None:
        state = self._db.execute(
            select(CollectionOffset).where(
                CollectionOffset.source_id == self._source.id,
                CollectionOffset.file_name == file_name,
            )
        ).scalar_one_or_none()
        if state is None:
            self._db.add(
                CollectionOffset(
                    source_id=self._source.id,
                    file_name=file_name,
                    generation=generation,
                    identity_key=identity_key,
                    offset=offset,
                )
            )
        else:
            state.generation = generation
            state.identity_key = identity_key
            state.offset = offset
        self._db.commit()


def sweep_directory_sources(*, sink: EventsSink, allowlist: list[str]) -> int:
    """扫描所有启用的 directory 数据源（scheduler 周期任务）。"""
    from app.db.postgres import session_scope

    dispatched = 0
    with session_scope() as db:
        sources = db.execute(
            select(DataSource).where(
                DataSource.source_type == DataSourceType.DIRECTORY,
            )
        ).scalars().all()
        for source in sources:
            collector = DirectoryCollector(db, source=source, sink=sink, allowlist=allowlist)
            try:
                results = collector.collect()
                dispatched += 1
                for r in results:
                    logger.info(
                        "collected %s gen=%s events=%s rotated=%s",
                        r.file_name, r.generation, r.events_emitted, r.rotated,
                    )
            except PathNotAllowedError as exc:
                logger.warning("source %s path not allowed: %s", source.id, exc)
            except Exception:
                logger.exception("collect source %s failed", source.id)
    return dispatched
