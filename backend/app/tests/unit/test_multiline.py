"""多行合并测试：Java/Python 堆栈、上限保护、起始规则。"""

from __future__ import annotations

import re

from app.normalization.line_splitter import RawLine
from app.normalization.multiline import MultilineAssembler

JAVA_STACK = [
    "2026-12-02 10:00:00.123 ERROR [main] c.app.Service - Failed to process order",
    "java.lang.NullPointerException: order is null",
    "\tat com.app.Service.handle(Service.java:42)",
    "\tat com.app.Controller.run(Controller.java:10)",
    "Caused by: java.io.IOException: socket closed",
    "\tat java.base/java.net.Socket.read(Socket.java:1)",
    "... 5 more",
]

PY_TRACEBACK = [
    "2026-12-02 10:00:00 ERROR worker crashed",
    "Traceback (most recent call last):",
    '  File "app.py", line 10, in run',
    "    do_work()",
    "ValueError: bad input",
]


def _lines(texts: list[str]) -> list[RawLine]:
    return [
        RawLine(line_no=i + 1, byte_start=0, byte_end=0, text=t, truncated=False, raw_bytes=b"")
        for i, t in enumerate(texts)
    ]


def _collect(assembler: MultilineAssembler, raws: list[RawLine]) -> list:
    blocks = []
    for rl in raws:
        blocks.extend(assembler.add(rl))
    blocks.extend(assembler.flush())
    return blocks


def test_java_stack_merged() -> None:
    blocks = _collect(MultilineAssembler(), _lines(JAVA_STACK))
    assert len(blocks) == 1
    assert blocks[0].line_start == 1
    assert blocks[0].line_end == 7
    assert "NullPointerException" in "\n".join(
        line.text for line in blocks[0].lines
    )


def test_python_traceback_merged() -> None:
    blocks = _collect(MultilineAssembler(), _lines(PY_TRACEBACK))
    assert len(blocks) == 1
    assert blocks[0].line_end == 5


def test_separate_events_not_merged() -> None:
    texts = ["2026-12-02 10:00:00 INFO a started", "2026-12-02 10:00:01 INFO b ready"]
    blocks = _collect(MultilineAssembler(), _lines(texts))
    assert len(blocks) == 2


def test_line_cap_truncates() -> None:
    assembler = MultilineAssembler(max_event_lines=3)
    head = "2026-12-02 10:00:00 ERROR x"
    conts = [f"\tat frame{i}" for i in range(10)]
    blocks = _collect(assembler, _lines([head, *conts]))
    # 第 3 行达到上限即关闭块，剩余续行成为独立块
    assert blocks[0].line_end == 3
    assert blocks[0].lines[0].text == head


def test_byte_cap_truncates() -> None:
    assembler = MultilineAssembler(max_event_bytes=60)
    head = "2026-12-02 10:00:00 ERROR x"
    conts = ["\tat " + "a" * 40 for _ in range(5)]
    blocks = _collect(assembler, _lines([head, *conts]))
    assert blocks[0].line_end >= 2  # 超字节上限提前关闭


def test_custom_start_regex() -> None:
    start = re.compile(r"^<<EVENT>>")
    texts = ["<<EVENT>> first", "\tcontinuation", "<<EVENT>> second"]
    blocks = _collect(MultilineAssembler(start_regex=start), _lines(texts))
    assert len(blocks) == 2


def test_snapshot_and_restore_open_block() -> None:
    """跨批续接原语：导出未闭合块后可在新 assembler 中恢复并继续合并。"""
    nl = chr(10)
    head = "2026-12-02 10:00:00.123 ERROR [main] c.app.Svc - boom" + nl
    first_part = head + "java.lang.IllegalStateException: closed" + nl
    second_part = "\tat app.Svc.run(Svc.java:9)" + nl

    a1 = MultilineAssembler()
    raws = [
        RawLine(line_no=i + 1, byte_start=0, byte_end=0, text=t, truncated=False, raw_bytes=b"")
        for i, t in enumerate(first_part.rstrip(nl).split(nl))
    ]
    out1 = []
    for r in raws:
        out1.extend(a1.add(r))
    assert out1 == []  # 堆栈未结束，无完整块
    snapshot = a1.snapshot_open()
    assert len(snapshot) == 2
    assert "boom" in snapshot[0]["text"]

    a2 = MultilineAssembler()
    a2.restore_open(snapshot)
    r2 = RawLine(line_no=3, byte_start=0, byte_end=0, text="\tat app.Svc.run(Svc.java:9)",
                 truncated=False, raw_bytes=b"")
    blocks = a2.add(r2)
    blocks.extend(a2.flush())
    assert len(blocks) == 1
    assert blocks[0].line_end == 3
    assert "boom" in blocks[0].lines[0].text
    assert "Svc.java" in blocks[0].lines[-1].text


def test_restore_empty_is_noop() -> None:
    a = MultilineAssembler()
    a.restore_open([])
    assert a.snapshot_open() == []
