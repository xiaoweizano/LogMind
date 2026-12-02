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
