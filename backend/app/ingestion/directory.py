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
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ingestion.batching import EventsSink, make_event_id
from app.ingestion.file_identity import stat_identity
from app.models import CollectionOffset, DataSource, LogFile
from app.models.enums import COLLECTIBLE_SOURCE_TYPES, DataSourceType, FileStatus, SourceStatus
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
    """单数据源的增量采集器。事件构造回调由调用方提供（写 CH + 位置字段）。

    source_type=FILE_TAIL 时 config 形如 {"path": "/abs/file.log"}，只采集该文件
    （与目录模式共用 offset/身份/轮转语义）。
    """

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
        results: list[CollectionResult] = []
        if self._source.source_type == DataSourceType.FILE_TAIL:
            target = Path(config.get("path", ""))
            resolved_file = assert_path_allowed(target, self._allowlist)
            if not resolved_file.is_file():
                logger.warning("collect: tail target missing %s", resolved_file)
                return results
            return [self._collect_file(resolved_file)]

        root = Path(config.get("path", ""))
        pattern = config.get("pattern", "*.log")
        # 递归匹配（globs/ 配置）：默认只扫根目录一层
        recursive = bool(config.get("recursive", False))
        resolved = assert_path_allowed(root, self._allowlist)
        if not resolved.is_dir():
            logger.warning("collect: root missing %s", resolved)
            return results
        archive_pattern = config.get("archive_pattern", "*.log.*.gz")
        entries = (
            sorted(p for p in resolved.rglob("*") if p.is_file())
            if recursive
            else sorted(resolved.iterdir())
        )
        for entry in entries:
            if not entry.is_file():
                continue
            if _match(entry.name, archive_pattern):
                try:
                    results.append(self._collect_archive(entry))
                except Exception:
                    logger.exception("collect archive failed for %s", entry)
                continue
            if not _match(entry.name, pattern):
                continue
            try:
                results.append(self._collect_file(entry))
            except Exception:
                logger.exception("collect failed for %s", entry)
        return results

    def _collect_file(self, path: Path) -> CollectionResult:
        identity = stat_identity(path)
        # 轮转判定用稳定标识（device:inode），不含 size/mtime（每次追加都会变化）。
        # 采集状态键 = 相对采集根的路径（目录模式下同名文件可能位于不同子目录；
        # docker 模式由子类覆写 qualifier 区分容器）。
        stable_key = f"{identity.device_id}:{identity.inode}"
        state_key = self._state_key(path)
        state = self._db.execute(
            select(CollectionOffset).where(
                CollectionOffset.source_id == self._source.id,
                CollectionOffset.file_name == state_key,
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

        log_file = self._ensure_log_file(
            self._display_name(path), stable_key, generation
        )
        events, new_offset = self._read_new_lines(
            path, offset, generation, log_file, state_key
        )
        self._upsert_state(state_key, generation, stable_key, new_offset)
        return CollectionResult(
            file_name=path.name,
            generation=generation,
            events_emitted=events,
            new_offset=new_offset,
            rotated=rotated,
        )

    def _state_key(self, path: Path) -> str:
        """采集状态键：相对采集根路径；无法计算时退回文件名。"""
        import json

        config = json.loads(str(self._source.config_json or "{}"))
        root = Path(config.get("path", ""))
        try:
            rel = path.resolve().relative_to(root.resolve())
            return rel.as_posix()[:255]
        except (ValueError, OSError):
            return path.name[:255]

    def _display_name(self, path: Path) -> str:
        """LogFile 展示名：相对根路径（可读且跨子目录唯一）。"""
        return self._state_key(path)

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

    def _collect_archive(self, path: Path) -> CollectionResult:
        """轮转压缩归档（*.log.1.gz 等）：文件不可变，整体解压后一次消费。

        安全限制：复用上传链路的压弹/成员数/压缩比校验（archive 模块）。
        byte_start/byte_end 为**解压后**逻辑偏移（以归档内容为准）。
        归档消费记录同样落在 collection_offsets（size 判等视为已完成）。
        """
        import time
        from datetime import UTC, datetime

        from app.core.config import get_settings
        from app.ingestion import archive as archive_mod

        settings = get_settings()
        identity = stat_identity(path)
        state_key = self._state_key(path)
        state = self._db.execute(
            select(CollectionOffset).where(
                CollectionOffset.source_id == self._source.id,
                CollectionOffset.file_name == state_key,
            )
        ).scalar_one_or_none()
        generation = 0
        if state is not None:
            # 归档不可变：大小未变即已消费完
            if state.offset >= identity.size_bytes:
                return CollectionResult(path.name, state.generation, 0, state.offset, False)
            generation = state.generation
        log_file = self._ensure_log_file(
            self._display_name(path), f"{identity.device_id}:{identity.inode}", generation
        )
        ingest_time = datetime.now(UTC)
        registry = ParserRegistry()
        batch_rows: list[dict] = []
        total_events = 0
        # 多成员归档按成员大小错开逻辑偏移，避免成员间 event_id 冲突
        member_base_offset = identity.size_bytes + 1
        extract_dir = self._archive_work_dir()

        def handle_text(text: str, logical_offset: int) -> None:
            nonlocal total_events
            if not text.strip():
                return
            parsed = registry.parse(text)
            event_id = make_event_id(
                source_id=str(self._source.id),
                file_generation=f"{generation}-arch",
                byte_start=logical_offset,
                byte_end=logical_offset + len(text.encode("utf-8")),
                parser_version="1",
            )
            batch_rows.append({
                "event_id": event_id,
                "project_id": str(log_file.project_id),
                "source_id": str(self._source.id),
                "file_id": str(log_file.id),
                "file_generation": str(generation),
                "byte_start": logical_offset,
                "byte_end": logical_offset + len(text.encode("utf-8")),
                "line_start": 0,
                "line_end": 0,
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
                "attributes": {"collector": "directory", "archive": path.name},
            })
            total_events += 1

        def consume_bytes(data: bytes, base_offset: int = 0) -> None:
            offset = base_offset
            for raw in data.split(b"\n"):
                text = raw.decode("utf-8", errors="replace").rstrip("\r")
                handle_text(text, offset)
                offset += len(raw) + 1

        if path.name.endswith((".gz", ".tgz")) and not path.name.endswith(".tar.gz"):
            member = archive_mod.extract_gzip(
                path, extract_dir,
                max_total_bytes=settings.max_archive_total_bytes,
                max_ratio=settings.max_archive_ratio,
            )
            consume_bytes(member.path.read_bytes())
            member.path.unlink(missing_ok=True)
        elif path.name.endswith(".zip"):
            for idx, m in enumerate(archive_mod.extract_zip(
                path, extract_dir,
                max_members=settings.max_archive_members,
                max_total_bytes=settings.max_archive_total_bytes,
                max_member_bytes=settings.max_archive_member_bytes,
                max_ratio=settings.max_archive_ratio,
            )):
                member_offset = member_base_offset * idx
                consume_bytes(m.path.read_bytes(), member_offset)
                m.path.unlink(missing_ok=True)
        elif path.name.endswith((".tar.gz", ".tgz")):
            for idx, m in enumerate(archive_mod.extract_targz(
                path, extract_dir,
                max_members=settings.max_archive_members,
                max_total_bytes=settings.max_archive_total_bytes,
                max_member_bytes=settings.max_archive_member_bytes,
                max_ratio=settings.max_archive_ratio,
            )):
                member_offset = member_base_offset * idx
                consume_bytes(m.path.read_bytes(), member_offset)
                m.path.unlink(missing_ok=True)

        if batch_rows:
            self._sink.write(batch_rows, batch_seq=int(time.time()))
        self._upsert_state(state_key, generation, f"{identity.device_id}:{identity.inode}",
                           identity.size_bytes)
        return CollectionResult(path.name, generation, total_events,
                                identity.size_bytes, state is not None)

    def _archive_work_dir(self) -> Path:
        from app.core.config import get_settings

        d = get_settings().data_dir / "temp" / "collector" / str(self._source.id)
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _read_new_lines(
        self,
        path: Path,
        offset: int,
        generation: int,
        log_file: LogFile,
        state_key: str | None = None,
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
        # 跨批续接（可选）：仅当上一批显式留下 pending 时恢复
        pending = self._load_pending(state_key or path.name, generation)
        if pending:
            assembler.restore_open(pending)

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

        # 跨批续接（可选，LOGMIND_COLLECTION_CROSS_BATCH_MULTILINE=1）：
        # 对持续写入的文件，未闭合块（如跨批次中途轮转的堆栈）暂存到
        # collection_pending_blocks，下一轮 restore_open 后继续拼接。默认关闭：
        # EOF 即 flush，避免日志停止增长时最后一个事件永久悬挂。
        from app.core.config import get_settings

        cross_batch = get_settings().collection_cross_batch_multiline
        if cross_batch:
            self._save_pending(
                state_key or path.name, generation, assembler.snapshot_open()
            )
        else:
            for done in assembler.flush():
                emit_block(done.lines)
            self._save_pending(state_key or path.name, generation, [])
        if batch_rows:
            self._sink.write(batch_rows, batch_seq=int(time.time()))
        # 注：pending 由调用方随 _upsert_state 一并提交
        return emitted, consumed_to

    def _load_pending(self, file_name: str, generation: int) -> list[dict]:
        from app.models import CollectionPendingBlock

        row = self._db.get(
            CollectionPendingBlock,
            {"source_id": self._source.id, "file_name": file_name, "generation": generation},
        )
        return list(row.lines_json) if row is not None else []

    def _save_pending(self, file_name: str, generation: int, rows: list[dict]) -> None:
        from app.models import CollectionPendingBlock

        row = self._db.get(
            CollectionPendingBlock,
            {"source_id": self._source.id, "file_name": file_name, "generation": generation},
        )
        if not rows:
            if row is not None:
                self._db.delete(row)
            return
        if row is None:
            self._db.add(CollectionPendingBlock(
                source_id=self._source.id,
                file_name=file_name,
                generation=generation,
                lines_json=rows,
            ))
        else:
            row.lines_json = rows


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


def sweep_collection_sources(
    *,
    sink: EventsSink,
    allowlist: list[str],
    source_types: tuple[str, ...] | None = None,
) -> int:
    """扫描所有启用的可采集数据源（scheduler 周期任务）。

    directory 与 file_tail 共用 DirectoryCollector；docker_json_file 由
    DockerJsonCollector 处理。只处理 status=active 的源（watch/stop 生效）。
    """
    from app.db.postgres import session_scope
    from app.ingestion.docker_json import DockerJsonCollector

    dispatched = 0
    with session_scope() as db:
        types = (
            [DataSourceType(t) for t in source_types]
            if source_types is not None
            else list(COLLECTIBLE_SOURCE_TYPES)
        )
        sources = db.execute(
            select(DataSource).where(
                DataSource.source_type.in_(types),
                DataSource.status == SourceStatus.ACTIVE,
            )
        ).scalars().all()
        for source in sources:
            try:
                if source.source_type == DataSourceType.DOCKER_JSON_FILE:
                    collector: Any = DockerJsonCollector(
                        db, source=source, sink=sink, allowlist=allowlist
                    )
                else:
                    collector = DirectoryCollector(
                        db, source=source, sink=sink, allowlist=allowlist
                    )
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


def sweep_directory_sources(*, sink: EventsSink, allowlist: list[str]) -> int:
    """兼容入口：全部采集类数据源。"""
    return sweep_collection_sources(sink=sink, allowlist=allowlist)
