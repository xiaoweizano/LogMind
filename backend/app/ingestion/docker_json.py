"""Docker json-file 容器日志采集（V1.1 扩展）。

格式（每个文件一行一个 JSON 信封）：
    {"log": "text\n", "stream": "stdout|stderr", "time": "2024-01-01T00:00:00.000000000Z",
     "attrs": {...}}
- 按容器目录（<container-id>/<container-id>-json.log）区分 offset 状态键。
- Docker 自身按 max-size 轮转：改名新建 → device:inode 变化 → generation+1（复用）。
- 仅消费完整 JSON 行；不完整尾行（写入中）留在文件末尾等待下一轮。
- 同一 JSON 内的嵌入换行按独立逻辑行处理，交给解析器/多行装配器合并。
"""

from __future__ import annotations

import json
import logging
import time
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select

from app.ingestion.batching import make_event_id
from app.ingestion.directory import (
    CollectionResult,
    DirectoryCollector,
    assert_path_allowed,
)
from app.ingestion.file_identity import stat_identity
from app.models import CollectionOffset, LogFile
from app.normalization.line_splitter import RawLine
from app.normalization.multiline import MultilineAssembler
from app.parsers.registry import ParserRegistry

logger = logging.getLogger(__name__)

DOCKER_LOG_SUFFIX = "-json.log"


def parse_docker_entry(raw: bytes) -> tuple[str, str, datetime] | None:
    """解析一行 Docker json-file 记录；非法/不完整返回 None。

    返回 (text, stream, time)；text 保留原始换行（可能多条逻辑行）。
    """
    try:
        entry = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None
    if not isinstance(entry, dict):
        return None
    text = entry.get("log")
    if not isinstance(text, str):
        return None
    stream = str(entry.get("stream", ""))
    ts = entry.get("time")
    event_time = datetime.now(UTC)
    if isinstance(ts, str):
        try:
            event_time = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        except ValueError:
            pass
    return text, stream, event_time


class DockerJsonCollector(DirectoryCollector):
    """Docker 容器日志采集：按容器目录扫描 *-json.log。

    config_json: {"container_log_dir": "/host/docker/containers"}
    或单容器目录 {"container_log_dir": ".../<container-id>"}。
    """

    def collect(self) -> list[CollectionResult]:
        from app.core.config import get_settings

        config = json.loads(str(self._source.config_json or "{}"))
        # 配置缺省时回退到全局挂载点（docker_log_dir），避免空路径直接报错
        raw_dir = config.get("container_log_dir") or str(get_settings().docker_log_dir)
        root = Path(raw_dir)
        resolved = assert_path_allowed(root, self._allowlist)
        results: list[CollectionResult] = []
        if not resolved.is_dir():
            logger.warning("docker collect: root missing %s", resolved)
            return results
        # 单容器目录（含 <dir>/<dir>-json.log）优先；否则按容器根目录扫描一层
        direct = resolved / f"{resolved.name}{DOCKER_LOG_SUFFIX}"
        if direct.is_file():
            candidates = [direct]
        else:
            candidates = sorted(resolved.glob(f"*/*{DOCKER_LOG_SUFFIX}"))
        candidates = self._with_discovered(resolved, candidates)
        for path in candidates:
            try:
                results.append(self._collect_file(path))
            except Exception:
                logger.exception("docker collect failed for %s", path)
        return results

    def _with_discovered(self, root: Path, candidates: list[Path]) -> list[Path]:
        """开启容器发现时，把运行中容器的日志路径并入候选（去重）。"""
        from app.core.config import get_settings

        settings = get_settings()
        if not settings.docker_discovery_enabled:
            return candidates
        from app.ingestion.docker_discovery import list_containers

        try:
            discovered = list_containers(
                socket_path=settings.docker_socket_path,
                log_dir=settings.docker_log_dir,
            )
        except Exception:
            logger.warning("docker discovery failed; scanning directory only", exc_info=True)
            return candidates
        seen = {p.resolve() for p in candidates}
        for container in discovered:
            path = container.log_path
            if path.is_file() and path.resolve() not in seen:
                try:
                    assert_path_allowed(path, self._allowlist)
                except Exception:
                    continue  # 未登记进 allowlist 的路径不采集
                candidates.append(path)
                seen.add(path.resolve())
        return candidates

    def _state_key(self, path: Path) -> str:
        from app.core.config import get_settings

        config = json.loads(str(self._source.config_json or "{}"))
        root = Path(config.get("container_log_dir") or str(get_settings().docker_log_dir))
        try:
            return path.resolve().relative_to(root.resolve()).as_posix()[:255]
        except (ValueError, OSError):
            return f"{path.parent.name}/{path.name}"[:255]

    def _read_new_lines(  # type: ignore[override]
        self,
        path: Path,
        offset: int,
        generation: int,
        log_file: LogFile,
        state_key: str | None = None,
    ) -> tuple[int, int]:
        stream = ""
        size = path.stat().st_size
        if size <= offset:
            return 0, offset
        with open(path, "rb") as f:
            f.seek(offset)
            data = f.read()
        last_newline = data.rfind(b"\n")
        if last_newline < 0:
            return 0, offset
        complete = data[: last_newline + 1]
        base = offset
        cursor = 0
        consumed_to = offset
        ingest_time = datetime.now(UTC)
        registry = ParserRegistry()
        assembler = MultilineAssembler()
        batch_rows: list[dict] = []
        emitted = 0

        def emit_block(lines: list[RawLine]) -> None:
            nonlocal emitted
            if not lines:
                return
            b_start = lines[0].byte_start
            b_end = lines[-1].byte_end
            text = "\n".join(line.text for line in lines)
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
                    "line_start": lines[0].line_no,
                    "line_end": lines[-1].line_no,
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
                    "attributes": {
                        "collector": "docker_json",
                        "container": path.parent.name,
                        "stream": stream,
                    },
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
            parsed_entry = parse_docker_entry(raw)
            if parsed_entry is None:
                continue  # 非法行/不完整 JSON：跳过（偏移照常前进）
            text, stream, _ = parsed_entry
            # 一条 Docker 记录内可能含多个逻辑行（应用一次写了多行）
            logical_offset = byte_start
            for part in text.split("\n"):
                part = part.rstrip("\r")
                logical_offset += len(part.encode("utf-8")) + 1
                if not part.strip():
                    continue
                raw_line = RawLine(
                    line_no=0,
                    byte_start=byte_start,
                    byte_end=byte_end,
                    text=part,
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

    def _collect_file(self, path: Path) -> CollectionResult:
        identity = stat_identity(path)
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
            shrank = identity.size_bytes < state.offset
            if same_file and not shrank:
                generation = state.generation
                offset = state.offset
            else:
                generation = state.generation + 1
                offset = 0
                rotated = True
        log_file = self._ensure_log_file(f"{path.parent.name}/{path.name}",
                                         stable_key, generation)
        events, new_offset = self._read_new_lines(
            path, offset, generation, log_file, state_key
        )
        self._upsert_state(state_key, generation, stable_key, new_offset)
        return CollectionResult(
            file_name=f"{path.parent.name}/{path.name}",
            generation=generation,
            events_emitted=events,
            new_offset=new_offset,
            rotated=rotated,
        )
