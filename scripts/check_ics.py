#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""校验生成的 ICS 是否符合 RFC 5545 的关键约束（供 CI 与本地自检使用）。

用法::

    python scripts/check_ics.py docs/ipo.ics

检查项：UTF-8 可解码、CRLF 行尾、单行 ≤75 字节、BEGIN/END 配对、
VEVENT 必备属性、UID 唯一、DTSTART 带时区参数、内嵌 VTIMEZONE。
"""

from __future__ import annotations

import re
import sys
from collections import Counter
from pathlib import Path

REQUIRED_EVENT_PROPS = ("UID", "DTSTAMP", "SUMMARY", "DTSTART")


def unfold(text: str) -> list[str]:
    """把折行还原成逻辑行（去掉 CRLF + 续行首空格）。"""
    logical: list[str] = []
    buffer = ""
    for line in text.split("\r\n"):
        if line.startswith((" ", "\t")):
            buffer += line[1:]
        else:
            if buffer:
                logical.append(buffer)
            buffer = line
    if buffer:
        logical.append(buffer)
    return logical


def main(argv: list[str]) -> int:
    path = Path(argv[1] if len(argv) > 1 else "docs/ipo.ics")
    if not path.exists():
        print(f"[error] 文件不存在：{path}", file=sys.stderr)
        return 2

    raw = path.read_bytes()
    problems: list[str] = []

    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        print(f"[error] 不是合法 UTF-8：{exc}", file=sys.stderr)
        return 1

    if re.search(rb"(?<!\r)\n", raw):
        problems.append("存在裸 LF，应为 CRLF 行尾")

    physical = [line for line in text.split("\r\n") if line]
    oversize = [line for line in physical if len(line.encode("utf-8")) > 75]
    if oversize:
        problems.append(f"{len(oversize)} 行超过 75 字节（首条：{oversize[0][:40]!r}）")

    logical = [line for line in unfold(text) if line]

    stack: list[str] = []
    for line in logical:
        if line.startswith("BEGIN:"):
            stack.append(line[6:].strip())
        elif line.startswith("END:"):
            name = line[4:].strip()
            if not stack or stack.pop() != name:
                problems.append(f"BEGIN/END 不匹配：{line}")
    if stack:
        problems.append(f"未闭合的块：{stack}")

    events: list[dict[str, str]] = []
    current: dict[str, str] | None = None
    for line in logical:
        if line == "BEGIN:VEVENT":
            current = {"__lines__": []}
        elif line == "END:VEVENT":
            if current is not None:
                events.append(current)
            current = None
        elif current is not None and ":" in line:
            current["__lines__"].append(line)  # type: ignore[index]
            key, value = line.split(":", 1)
            # 去掉属性参数（如 DTSTART;TZID=Asia/Shanghai → DTSTART）
            current[key.split(";", 1)[0].upper()] = value

    for index, event in enumerate(events, start=1):
        missing = [prop for prop in REQUIRED_EVENT_PROPS if prop not in event]
        if missing:
            problems.append(f"第 {index} 个事件缺少 {missing}")
        start_line = next(
            (line for line in event["__lines__"] if line.upper().startswith("DTSTART")), ""
        )
        if start_line and "TZID=" not in start_line.upper() and "VALUE=DATE" not in start_line.upper():
            problems.append(f"第 {index} 个事件 DTSTART 既无 TZID 也非全天：{start_line}")

    uids = [event.get("UID", "") for event in events]
    duplicated = [uid for uid, count in Counter(uids).items() if count > 1]
    if duplicated:
        problems.append(f"UID 重复：{duplicated[:3]}")

    if "BEGIN:VTIMEZONE" not in logical:
        problems.append("缺少 VTIMEZONE 块")
    if not events:
        problems.append("没有任何 VEVENT")

    kinds = Counter()
    for event in events:
        title = event.get("SUMMARY", "")
        for label in ("申购", "缴款", "上市"):
            if f"新股{label}" in title:
                kinds[label] += 1

    print(f"文件：{path}（{len(raw):,} 字节，{len(events)} 个事件）")
    # 只列出实际出现的事件类型，避免默认只开申购时印出「缴款 0 / 上市 0」
    present = [(label, kinds[label]) for label in ("申购", "缴款", "上市") if kinds[label]]
    print("事件构成：" + (" / ".join(f"{label} {count}" for label, count in present) or "无"))

    if problems:
        print("\n校验未通过：", file=sys.stderr)
        for item in problems:
            print(f"  - {item}", file=sys.stderr)
        return 1

    print("校验通过 ✓")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
