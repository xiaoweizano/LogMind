"""Docker json-file 采集单测：信封解析、偏移/去重、partial 尾行、轮转语义。"""

from __future__ import annotations

import json
from pathlib import Path


class RecordingSink:
    def __init__(self) -> None:
        self.rows: list[dict] = []
        self.batches = 0

    def write(self, rows: list[dict], batch_seq: int) -> None:
        del batch_seq
        self.rows.extend(rows)
        self.batches += 1

    def close(self) -> None:
        pass


def _entry(
    log: str, *, stream: str = "stdout", ts: str = "2026-06-01T10:00:00.000000000Z"
) -> bytes:
    return json.dumps(
        {"log": log, "stream": stream, "time": ts, "attrs": {}}
    ).encode() + b"\n"


def test_parse_docker_entry_ok() -> None:
    from app.ingestion.docker_json import parse_docker_entry

    raw = _entry("2026-06-01 10:00:00 ERROR payment timeout\n")
    parsed = parse_docker_entry(raw.rstrip(b"\n"))
    assert parsed is not None
    text, stream, ts = parsed
    assert text == "2026-06-01 10:00:00 ERROR payment timeout\n"
    assert stream == "stdout"
    assert ts.tzinfo is not None


def test_parse_docker_entry_invalid() -> None:
    from app.ingestion.docker_json import parse_docker_entry

    assert parse_docker_entry(b"not json") is None
    assert parse_docker_entry(b'{"no_log": 1}') is None
    assert parse_docker_entry(b'{"log": 123}') is None
    assert parse_docker_entry(b'{"log": "x"') is None  # 截断 JSON


def test_parse_docker_entry_bad_time_falls_back() -> None:
    from app.ingestion.docker_json import parse_docker_entry

    parsed = parse_docker_entry(b'{"log": "hello\\n", "stream": "stderr", "time": "bad"}')
    assert parsed is not None
    assert parsed[1] == "stderr"


class _FakeResult:
    def __init__(self, value):  # type: ignore[no-untyped-def]
        self._value = value

    def scalar_one_or_none(self):  # type: ignore[no-untyped-def]
        return self._value

    def scalars(self):  # type: ignore[no-untyped-def]
        return self

    def first(self):  # type: ignore[no-untyped-def]
        return self._value


class FakeDb:
    """最小 SQLAlchemy Session 替身：内存存放 offset / log_file / generation。"""

    def __init__(self) -> None:
        self.offsets: dict[str, object] = {}
        self.log_files: dict[str, object] = {}
        self.generations: set[tuple[object, int]] = set()
        self._last = None

    def execute(self, stmt):  # type: ignore[no-untyped-def]

        from app.models import CollectionOffset, FileGeneration, LogFile

        col = (getattr(stmt, "column_descriptions", None) or [{}])[0]
        entity = col.get("entity")
        if entity is CollectionOffset:
            self._last = "offset"
            return _FakeResult(None)
        if entity is LogFile:
            self._last = "logfile"
            return _FakeResult(None)
        if entity is FileGeneration:
            self._last = "gen"
            return _FakeResult(None)
        return _FakeResult(None)

    def add(self, obj) -> None:  # type: ignore[no-untyped-def]
        import uuid

        from app.models import CollectionOffset, FileGeneration, LogFile

        if isinstance(obj, CollectionOffset):
            self.offsets[obj.file_name] = obj
        elif isinstance(obj, LogFile):
            if obj.id is None:
                obj.id = uuid.uuid4()
            self.log_files[obj.original_name] = obj
        elif isinstance(obj, FileGeneration):
            if obj.id is None:
                obj.id = uuid.uuid4()

    def flush(self) -> None:
        pass

    def commit(self) -> None:
        pass


def _make_docker_source(tmp_path: Path, container_root: Path):  # type: ignore[no-untyped-def]
    import uuid

    from app.models import DataSource
    from app.models.enums import DataSourceType, SourceStatus

    source = DataSource(
        project_id=uuid.uuid4(),
        name="docker",
        source_type=DataSourceType.DOCKER_JSON_FILE,
        config_json=json.dumps({"container_log_dir": str(container_root)}),
        status=SourceStatus.ACTIVE,
        created_by=uuid.uuid4(),
    )
    source.id = uuid.uuid4()  # type: ignore[attr-defined]
    return source


def test_docker_collector_reads_container_dir(tmp_path: Path) -> None:
    from app.ingestion.docker_json import DockerJsonCollector

    container = tmp_path / "abc123"
    container.mkdir()
    logfile = container / "abc123-json.log"
    logfile.write_bytes(
        _entry("2026-06-01 10:00:00 ERROR db timeout\n")
        + _entry("2026-06-01 10:00:01 INFO ok\n", stream="stdout")
    )
    source = _make_docker_source(tmp_path, container)
    sink = RecordingSink()
    collector = DockerJsonCollector(
        FakeDb(), source=source, sink=sink, allowlist=[str(tmp_path)]  # type: ignore[arg-type]
    )
    results = collector.collect()
    assert len(results) == 1
    assert results[0].events_emitted == 2
    assert sink.batches == 1
    assert [r["level"] for r in sink.rows] == ["ERROR", "INFO"]
    assert sink.rows[0]["attributes"]["collector"] == "docker_json"
    assert sink.rows[0]["attributes"]["container"] == "abc123"


def test_docker_collector_skips_partial_tail(tmp_path: Path) -> None:
    from app.ingestion.docker_json import DockerJsonCollector

    container = tmp_path / "c1"
    container.mkdir()
    logfile = container / "c1-json.log"
    complete = _entry("2026-06-01 10:00:00 INFO ok\n")
    logfile.write_bytes(complete + b'{"log": "partial')
    source = _make_docker_source(tmp_path, container)
    sink = RecordingSink()
    collector = DockerJsonCollector(
        FakeDb(), source=source, sink=sink, allowlist=[str(tmp_path)]  # type: ignore[arg-type]
    )
    results = collector.collect()
    assert results[0].events_emitted == 1  # partial 行不产出
    assert results[0].new_offset == len(complete)


def test_docker_entry_embedded_newlines_split() -> None:
    from app.ingestion.docker_json import parse_docker_entry

    raw = json.dumps({
        "log": "line1\nline2\n", "stream": "stdout", "time": "2026-06-01T10:00:00Z",
    }).encode()
    parsed = parse_docker_entry(raw)
    assert parsed is not None
    assert parsed[0].count("\n") == 2


def test_docker_display_name_uses_container_prefix(tmp_path: Path) -> None:
    import uuid

    from app.ingestion.docker_json import DockerJsonCollector
    from app.models import DataSource
    from app.models.enums import DataSourceType, SourceStatus

    root = tmp_path / "containers"
    container = root / "deadbeef"
    container.mkdir(parents=True)
    logfile = container / "deadbeef-json.log"
    logfile.write_bytes(b"")

    source = DataSource(
        project_id=uuid.uuid4(),
        name="d",
        source_type=DataSourceType.DOCKER_JSON_FILE,
        config_json=json.dumps({"container_log_dir": str(root)}),
        status=SourceStatus.ACTIVE,
        created_by=uuid.uuid4(),
    )
    source.id = uuid.uuid4()  # type: ignore[attr-defined]
    collector = DockerJsonCollector(
        None, source=source, sink=RecordingSink(), allowlist=[str(tmp_path)]  # type: ignore[arg-type]
    )
    assert collector._state_key(logfile) == "deadbeef/deadbeef-json.log"


def test_collect_falls_back_to_default_docker_log_dir(
    tmp_path: Path, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    """config 缺 container_log_dir 时使用 settings.docker_log_dir。"""
    import uuid

    from app.core.config import get_settings
    from app.ingestion.docker_json import DockerJsonCollector
    from app.models import DataSource
    from app.models.enums import DataSourceType, SourceStatus

    container = tmp_path / "cfg1"
    container.mkdir()
    (container / "cfg1-json.log").write_bytes(
        _entry("2026-06-01 10:00:00 ERROR fallback\n")
    )
    settings = get_settings()
    monkeypatch.setattr(settings, "docker_log_dir", tmp_path)

    source = DataSource(
        project_id=uuid.uuid4(),
        name="d",
        source_type=DataSourceType.DOCKER_JSON_FILE,
        config_json="{}",  # 未指定 container_log_dir
        status=SourceStatus.ACTIVE,
        created_by=uuid.uuid4(),
    )
    source.id = uuid.uuid4()  # type: ignore[attr-defined]
    sink = RecordingSink()
    collector = DockerJsonCollector(
        FakeDb(), source=source, sink=sink, allowlist=[str(tmp_path)]  # type: ignore[arg-type]
    )
    results = collector.collect()
    assert len(results) == 1
    assert results[0].events_emitted == 1
