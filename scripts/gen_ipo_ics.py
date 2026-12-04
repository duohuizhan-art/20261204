#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""A 股打新日历（iCalendar）生成器。

数据源
------
AKShare 的 ``stock_xgsglb_em``（东方财富「新股申购与中签查询」）。

每只新股最多产出三类事件，时间统一按 ``Asia/Shanghai`` 解释：

==============  ==================================  ==============================
事件            时间                                标题示例
==============  ==================================  ==============================
申购（T 日）    申购日 09:30-15:00                  ``新股申购 301234 某某股份``
缴款（T+2）     缴款日 09:00-16:00                  ``新股缴款 301234 某某股份``
上市            上市日（全天）                      ``新股上市 301234 某某股份``
==============  ==================================  ==============================

用法
----
::

    python scripts/gen_ipo_ics.py --output docs/ipo.ics
    python scripts/gen_ipo_ics.py --dump-columns           # 只诊断列名映射
    python scripts/gen_ipo_ics.py --from-csv raw.csv       # 用离线快照调试
    python scripts/gen_ipo_ics.py --save-csv raw.csv       # 顺手保存原始数据

设计要点
--------
* **列名兼容**：先按归一化后的完全匹配，再按包含关系兜底；东财/akshare 改字段名
  （``中签公布日期`` → ``中签号公布日`` 之类）时只需在 ``COLUMN_ALIASES`` 补别名。
* **时区**：``zoneinfo`` 优先；Windows 未装 ``tzdata`` 时退化为固定 ``+08:00``
  （中国自 1991 年起无夏令时，二者等价）。
* **RFC 5545**：按 UTF-8 字节在 75 字节处折行，不会把中文切成乱码；文本转义
  ``\\ ; ,`` 与换行；``VTIMEZONE`` 内嵌，保证 Outlook/Google/Apple 都能识别。
* **幂等**：UID 由 ``(事件类型, 代码, 日期)`` 决定，重复生成只更新不重复。
"""

from __future__ import annotations

import argparse
import hashlib
import math
import re
import sys
import time
from dataclasses import dataclass
from datetime import date, datetime, time as dtime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Sequence

# --------------------------------------------------------------------------- #
# 常量
# --------------------------------------------------------------------------- #

DEFAULT_TZ = "Asia/Shanghai"
UID_DOMAIN = "ashare-ipo-ics"

#: 申购窗口（A 股网上申购时间 9:30-11:30 / 13:00-15:00，用一段连续区间表示）
SUBSCRIPTION_WINDOW = (dtime(9, 30), dtime(15, 0))
#: 缴款窗口（银证转账 / 日终扣款，通常 16:00 前完成）
PAYMENT_WINDOW = (dtime(9, 0), dtime(16, 0))

KINDS: dict[str, str] = {
    "subscription": "申购",
    "payment": "缴款",
    "listing": "上市",
}
KIND_SORT = {"subscription": 0, "payment": 1, "listing": 2}

#: 每个规范化字段的候选列名（按优先级排列）。
#: 说明：akshare 1.20.x 的实测列名放在最前面；同时保留历史上出现过的写法，
#: 以及 symbol="北交所" 分支（另一套 reportName）返回的写法。
COLUMN_ALIASES: dict[str, tuple[str, ...]] = {
    "code": ("股票代码", "证券代码", "代码", "带市场标识股票代码"),
    "name": ("股票简称", "证券简称", "简称", "股票名称", "名称"),
    "sub_code": ("申购代码", "网上申购代码"),
    "exchange": ("交易所", "交易市场"),
    "board": ("板块", "上市板块"),
    "price": ("发行价格", "发行价", "申购价格", "定价"),
    "sub_date": ("申购日期", "申购日", "网上发行日期", "发行日期"),
    "pay_date": ("中签缴款日期", "缴款日期", "缴款日", "网上申购缴款日期", "中签缴款日"),
    "lottery_date": (
        "中签号公布日",
        "中签公布日期",
        "中签公布日",
        "中签号公布日期",
        "中签结果公布日期",
        "摇号结果公布日期",
        "发行结果公告日期",
    ),
    "listing_date": ("上市日期", "上市日", "上市首日-上市日", "首发上市日期"),
    "issue_total": ("发行总数", "发行总量", "发行数量", "预计发行数量"),
    "online_total": ("网上发行", "网上-发行数量", "网上发行数量", "网上发行股数"),
    "online_upper": ("申购上限", "网上-申购上限", "网上申购上限", "单一账户申购上限"),
    "top_mv": ("顶格申购需配市值", "顶格申购市值", "网上-顶格所需资金", "顶格所需资金"),
    "issue_pe": ("发行市盈率", "市盈率"),
    "industry_pe": ("行业市盈率",),
    "winning_rate": ("中签率", "网上中签率"),
}

EMPTY_TOKENS = {"", "-", "--", "---", "nan", "nat", "none", "null", "待上市", "待定"}

# --------------------------------------------------------------------------- #
# 时区
# --------------------------------------------------------------------------- #


def load_timezone(name: str = DEFAULT_TZ) -> timezone | Any:
    """返回 tzinfo；Windows 缺 tzdata 时退化为固定偏移，保证脚本不崩。"""
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo(name)
    except Exception:  # noqa: BLE001 - ZoneInfoNotFoundError / ImportError
        print(
            f"[warn] 找不到时区数据 {name!r}，退化为固定 +08:00（中国无夏令时，等价）。"
            "如需完整 tz 数据库：pip install tzdata",
            file=sys.stderr,
        )
        return timezone(timedelta(hours=8), name)


def tz_name(tz: Any) -> str:
    """取出可写入 ICS 的 TZID 字符串。"""
    return getattr(tz, "key", None) or getattr(tz, "tzname", None) or DEFAULT_TZ


# --------------------------------------------------------------------------- #
# 列名解析
# --------------------------------------------------------------------------- #

_BRACKET_RE = re.compile(r"[（(\[【].*?[）)\]】]")
_WS_RE = re.compile(r"[\s\u3000]+")
_PUNCT_RE = re.compile(r"[：:，,、_\-—/·.]+")


def normalize_header(raw: Any) -> str:
    """归一化列名：去掉括号注释、空白、标点，便于跨版本比对。"""
    text = str(raw)
    text = _BRACKET_RE.sub("", text)
    text = _WS_RE.sub("", text)
    text = _PUNCT_RE.sub("", text)
    return text


def resolve_columns(columns: Sequence[Any]) -> dict[str, Any]:
    """把 DataFrame 的实际列名映射到规范化字段。

    两轮策略：
    1. 归一化后完全相等（最可靠）；
    2. 互相包含（``网上-发行数量`` ⊃ ``网上发行数量``），仅补未命中的字段。

    已经被占用的列不会被二次分配，避免 ``申购代码`` 被误当作 ``股票代码``。
    """
    norm_to_col: dict[str, Any] = {}
    for col in columns:
        norm_to_col.setdefault(normalize_header(col), col)

    mapping: dict[str, Any] = {}
    used: set[Any] = set()

    for field, aliases in COLUMN_ALIASES.items():
        for alias in aliases:
            col = norm_to_col.get(normalize_header(alias))
            if col is not None and col not in used:
                mapping[field] = col
                used.add(col)
                break

    for field, aliases in COLUMN_ALIASES.items():
        if field in mapping:
            continue
        found: Any | None = None
        for alias in aliases:
            norm_alias = normalize_header(alias)
            if len(norm_alias) < 2:
                continue
            for col in columns:
                if col in used:
                    continue
                norm_col = normalize_header(col)
                if len(norm_col) < 2:
                    continue
                if norm_alias in norm_col or norm_col in norm_alias:
                    found = col
                    break
            if found is not None:
                break
        if found is not None:
            mapping[field] = found
            used.add(found)

    return mapping


def describe_mapping(columns: Sequence[Any], mapping: dict[str, Any]) -> str:
    """生成可读的列名诊断报告。"""
    lines = ["实际列名："]
    lines += [f"  - {col}" for col in columns]
    lines.append("")
    lines.append("字段映射：")
    for field in COLUMN_ALIASES:
        lines.append(f"  {field:<14} -> {mapping.get(field, '（未找到，降级为空）')}")
    missing = [f for f in ("code", "name", "sub_date") if f not in mapping]
    if missing:
        lines.append("")
        lines.append(f"[warn] 关键字段缺失：{', '.join(missing)}")
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# 值清洗
# --------------------------------------------------------------------------- #


def as_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and math.isnan(value):
        return ""
    text = str(value).strip()
    return "" if text.lower() in EMPTY_TOKENS else text


def as_float(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
        return None if math.isnan(number) or math.isinf(number) else number
    text = as_text(value).replace(",", "")
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


_DATE_RE = re.compile(r"(\d{4})\s*[-/.年]?\s*(\d{1,2})\s*[-/.月]?\s*(\d{1,2})")


def parse_date(value: Any) -> date | None:
    """把 ``2024-04-02`` / ``2024/4/2`` / ``20240402`` / ``2024年4月2日`` 等解析成 date。"""
    if value is None:
        return None

    # NaN / pd.NaT：自身不等于自身。必须在 isinstance 判断之前拦截——
    # pd.NaT 继承自 datetime，否则 .date() 会把 NaT 原样返回。
    try:
        if value != value:
            return None
    except Exception:  # noqa: BLE001 - 某些类型的比较可能抛异常
        pass

    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value

    text = str(value).strip()
    if not text or text.lower() in EMPTY_TOKENS:
        return None

    match = _DATE_RE.search(text)
    if not match:
        return None
    try:
        return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        return None


def fmt_num(value: Any, digits: int = 2) -> str:
    number = as_float(value)
    if number is None:
        return ""
    if abs(number - round(number)) < 1e-9:
        return f"{int(round(number)):,}"
    text = f"{number:,.{digits}f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


def iso(value: date | None) -> str:
    return value.isoformat() if value else "待定"


# --------------------------------------------------------------------------- #
# 数据模型
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class Ipo:
    """一只新股的可日历化信息。"""

    code: str
    name: str
    sub_code: str = ""
    exchange: str = ""
    board: str = ""
    price: float | None = None
    sub_date: date | None = None
    pay_date: date | None = None
    lottery_date: date | None = None
    listing_date: date | None = None
    issue_total: float | None = None
    online_total: float | None = None
    online_upper: float | None = None
    top_mv: float | None = None
    issue_pe: float | None = None
    industry_pe: float | None = None
    winning_rate: float | None = None

    @property
    def label(self) -> str:
        return f"{self.code} {self.name}".strip()

    @property
    def effective_pay_date(self) -> date | None:
        """缴款日：优先取显式缴款日期，否则用中签公布日（T+2 两者同日）。"""
        return self.pay_date or self.lottery_date


@dataclass(frozen=True)
class CalEvent:
    kind: str
    ipo: Ipo
    day: date
    start: datetime | None
    end: datetime | None

    @property
    def all_day(self) -> bool:
        return self.start is None

    @property
    def sort_key(self) -> tuple[date, int, str]:
        return (self.day, KIND_SORT.get(self.kind, 9), self.ipo.code)


def build_ipos(rows: Iterable[dict[str, Any]], mapping: dict[str, Any]) -> list[Ipo]:
    """把原始行转换成 Ipo 列表（去重、剔除无代码/无名称的行）。"""

    def cell(row: dict[str, Any], field: str) -> Any:
        col = mapping.get(field)
        return None if col is None else row.get(col)

    result: list[Ipo] = []
    seen: set[tuple[str, date | None]] = set()

    for row in rows:
        code = as_text(cell(row, "code"))
        name = as_text(cell(row, "name"))
        if not code and not name:
            continue

        ipo = Ipo(
            code=code or as_text(cell(row, "sub_code")),
            name=name,
            sub_code=as_text(cell(row, "sub_code")),
            exchange=as_text(cell(row, "exchange")),
            board=as_text(cell(row, "board")),
            price=as_float(cell(row, "price")),
            sub_date=parse_date(cell(row, "sub_date")),
            pay_date=parse_date(cell(row, "pay_date")),
            lottery_date=parse_date(cell(row, "lottery_date")),
            listing_date=parse_date(cell(row, "listing_date")),
            issue_total=as_float(cell(row, "issue_total")),
            online_total=as_float(cell(row, "online_total")),
            online_upper=as_float(cell(row, "online_upper")),
            top_mv=as_float(cell(row, "top_mv")),
            issue_pe=as_float(cell(row, "issue_pe")),
            industry_pe=as_float(cell(row, "industry_pe")),
            winning_rate=as_float(cell(row, "winning_rate")),
        )

        key = (ipo.code, ipo.sub_date)
        if key in seen:
            continue
        seen.add(key)
        result.append(ipo)

    return result


# --------------------------------------------------------------------------- #
# 事件生成
# --------------------------------------------------------------------------- #


def events_for(ipo: Ipo, tz: Any, kinds: set[str]) -> list[CalEvent]:
    events: list[CalEvent] = []

    if "subscription" in kinds and ipo.sub_date:
        start, end = SUBSCRIPTION_WINDOW
        events.append(
            CalEvent(
                kind="subscription",
                ipo=ipo,
                day=ipo.sub_date,
                start=datetime.combine(ipo.sub_date, start, tzinfo=tz),
                end=datetime.combine(ipo.sub_date, end, tzinfo=tz),
            )
        )

    pay_date = ipo.effective_pay_date
    if "payment" in kinds and pay_date:
        start, end = PAYMENT_WINDOW
        events.append(
            CalEvent(
                kind="payment",
                ipo=ipo,
                day=pay_date,
                start=datetime.combine(pay_date, start, tzinfo=tz),
                end=datetime.combine(pay_date, end, tzinfo=tz),
            )
        )

    if "listing" in kinds and ipo.listing_date:
        events.append(
            CalEvent(kind="listing", ipo=ipo, day=ipo.listing_date, start=None, end=None)
        )

    return events


def event_description(event: CalEvent) -> str:
    ipo = event.ipo
    lines: list[str] = []

    if ipo.sub_code and ipo.sub_code != ipo.code:
        lines.append(f"申购代码：{ipo.sub_code}")
    if ipo.board or ipo.exchange:
        lines.append(f"板块：{ipo.board or ipo.exchange}")
    if ipo.price is not None:
        lines.append(f"发行价格：{fmt_num(ipo.price)} 元/股")
    if ipo.issue_pe is not None:
        lines.append(f"发行市盈率：{fmt_num(ipo.issue_pe)}")
    if ipo.industry_pe is not None:
        lines.append(f"行业市盈率：{fmt_num(ipo.industry_pe)}")
    if ipo.online_upper is not None:
        lines.append(f"申购上限：{fmt_num(ipo.online_upper)} 股")
    if ipo.top_mv is not None:
        lines.append(f"顶格申购需配市值：{fmt_num(ipo.top_mv)} 万元")
    if ipo.issue_total is not None:
        lines.append(f"发行总数：{fmt_num(ipo.issue_total)} 万股")
    if ipo.online_total is not None:
        lines.append(f"网上发行：{fmt_num(ipo.online_total / 10000)} 万股")
    if ipo.winning_rate is not None:
        lines.append(f"中签率：{fmt_num(ipo.winning_rate, 4)} %")

    lines.append(f"申购日：{iso(ipo.sub_date)}")
    if ipo.lottery_date:
        lines.append(f"中签公布日：{iso(ipo.lottery_date)}")
    if ipo.effective_pay_date:
        lines.append(f"缴款日：{iso(ipo.effective_pay_date)}")
    lines.append(f"上市日期：{iso(ipo.listing_date)}")

    if event.kind == "payment":
        lines.append("提示：请在 16:00 前保证资金账户余额充足，否则视为放弃认购。")
    lines.append("数据来源：AKShare · 东方财富「新股申购与中签查询」")

    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# iCalendar 序列化（RFC 5545）
# --------------------------------------------------------------------------- #


def ics_escape(text: str) -> str:
    """转义 TEXT 值：反斜杠、分号、逗号、换行。"""
    return (
        text.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
        .replace("\r", "\\n")
    )


def fold_line(line: str, limit: int = 75) -> str:
    """按 UTF-8 字节折行，绝不切断多字节字符（RFC 5545 §3.1）。"""
    chunks: list[str] = []
    current: list[str] = []
    current_len = 0
    capacity = limit

    for char in line:
        size = len(char.encode("utf-8"))
        if current_len + size > capacity:
            chunks.append("".join(current))
            current = [char]
            current_len = size
            capacity = limit - 1  # 续行以空格开头，占 1 字节
        else:
            current.append(char)
            current_len += size
    chunks.append("".join(current))

    return "\r\n ".join(chunks)


def vtimezone_block(tzid: str) -> list[str]:
    """内嵌 Asia/Shanghai 定义（固定 +08:00，无 DST）。"""
    return [
        "BEGIN:VTIMEZONE",
        f"TZID:{tzid}",
        f"X-LIC-LOCATION:{tzid}",
        "BEGIN:STANDARD",
        "DTSTART:19700101T000000",
        "TZOFFSETFROM:+0800",
        "TZOFFSETTO:+0800",
        "TZNAME:CST",
        "END:STANDARD",
        "END:VTIMEZONE",
    ]


def vevent_block(event: CalEvent, tzid: str, stamp: str) -> list[str]:
    ipo = event.ipo
    title = f"新股{KINDS[event.kind]} {ipo.label}".strip()

    uid_source = f"{event.kind}|{ipo.code}|{event.day.isoformat()}"
    uid_digest = hashlib.sha1(uid_source.encode("utf-8")).hexdigest()[:20]
    uid = f"{uid_digest}@{UID_DOMAIN}"

    lines = [
        "BEGIN:VEVENT",
        f"UID:{uid}",
        f"DTSTAMP:{stamp}",
        f"SUMMARY:{ics_escape(title)}",
    ]

    if event.all_day:
        lines.append(f"DTSTART;VALUE=DATE:{event.day.strftime('%Y%m%d')}")
        tomorrow = event.day + timedelta(days=1)
        lines.append(f"DTEND;VALUE=DATE:{tomorrow.strftime('%Y%m%d')}")
    else:
        assert event.start is not None and event.end is not None
        lines.append(f"DTSTART;TZID={tzid}:{event.start.strftime('%Y%m%dT%H%M%S')}")
        lines.append(f"DTEND;TZID={tzid}:{event.end.strftime('%Y%m%dT%H%M%S')}")

    lines.append(f"DESCRIPTION:{ics_escape(event_description(event))}")
    lines.append(f"CATEGORIES:打新,{KINDS[event.kind]}")
    lines.append("STATUS:CONFIRMED")
    lines.append("TRANSP:TRANSPARENT")
    lines.append("SEQUENCE:0")

    if event.kind in ("subscription", "payment"):
        lead_minutes = 30 if event.kind == "subscription" else 120
        lines += [
            "BEGIN:VALARM",
            "ACTION:DISPLAY",
            f"DESCRIPTION:{ics_escape(title)}",
            f"TRIGGER:-PT{lead_minutes}M",
            "END:VALARM",
        ]

    lines.append("END:VEVENT")
    return lines


def build_calendar(
    events: Sequence[CalEvent],
    tz: Any,
    calendar_name: str,
    calendar_desc: str,
) -> str:
    tzid = tz_name(tz)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//ashare-ipo-ics//gen_ipo_ics.py//CN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-CALNAME:{ics_escape(calendar_name)}",
        f"X-WR-CALDESC:{ics_escape(calendar_desc)}",
        f"X-WR-TIMEZONE:{tzid}",
        "REFRESH-INTERVAL;VALUE=DURATION:PT12H",
        "X-PUBLISHED-TTL:PT12H",
    ]
    lines += vtimezone_block(tzid)

    for event in events:
        lines += vevent_block(event, tzid, stamp)

    lines.append("END:VCALENDAR")
    return "\r\n".join(fold_line(line) for line in lines) + "\r\n"


# --------------------------------------------------------------------------- #
# 数据获取
# --------------------------------------------------------------------------- #


class FetchError(RuntimeError):
    """akshare 拉取失败。"""


def fetch_dataframe(symbol: str, retries: int = 3, verbose: bool = False):
    """调用 ``stock_xgsglb_em``，带重试与签名兼容。"""
    try:
        import akshare as ak
    except ImportError as exc:  # pragma: no cover
        raise FetchError(
            "未安装 akshare。请先执行：pip install -r requirements.txt"
        ) from exc

    func = getattr(ak, "stock_xgsglb_em", None)
    if func is None:
        raise FetchError(
            "当前 akshare 版本没有 stock_xgsglb_em（请升级：pip install -U akshare）"
        )

    # 不同版本签名不同：1.20.x 只有 symbol；旧版本可能还有 market。
    call_variants = (
        lambda: func(symbol=symbol),
        lambda: func(symbol=symbol, market="沪深京"),
        lambda: func(),
    )

    last_error: Exception | None = None
    for attempt in range(1, retries + 1):
        for index, call in enumerate(call_variants):
            try:
                frame = call()
            except TypeError as exc:  # 参数不被支持，换下一个变体
                last_error = exc
                continue
            except Exception as exc:  # noqa: BLE001 - 网络/JSON 解析等
                last_error = exc
                if verbose:
                    print(f"[warn] 第 {attempt} 次尝试（变体 {index}）失败：{exc}", file=sys.stderr)
                break
            if frame is not None and len(frame) > 0:
                if verbose:
                    print(f"[info] 取到 {len(frame)} 行，变体 {index}，尝试 #{attempt}")
                return frame
            last_error = FetchError("接口返回空数据")
            break

        if attempt < retries:
            delay = 3 * attempt
            if verbose:
                print(f"[warn] 稍后重试（{delay}s）…", file=sys.stderr)
            time.sleep(delay)

    raise FetchError(f"拉取 stock_xgsglb_em 失败：{last_error}")


def read_csv(path: Path):
    import pandas as pd

    return pd.read_csv(path, dtype=str, keep_default_na=False)


# --------------------------------------------------------------------------- #
# 主流程
# --------------------------------------------------------------------------- #


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="生成 A 股打新（申购/缴款/上市）iCalendar 文件",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "示例：\n"
            "  python scripts/gen_ipo_ics.py\n"
            "  python scripts/gen_ipo_ics.py --output docs/ipo.ics --future-days 240\n"
            "  python scripts/gen_ipo_ics.py --dump-columns\n"
        ),
    )
    parser.add_argument("--output", type=Path, default=Path("docs/ipo.ics"), help="输出 ICS 路径")
    parser.add_argument(
        "--symbol",
        default="全部股票",
        help='akshare 的 symbol，可选 全部股票/沪市主板/科创板/深市主板/创业板/北交所',
    )
    parser.add_argument(
        "--kinds",
        default="subscription,payment,listing",
        help="要生成的事件类型，逗号分隔（subscription,payment,listing）",
    )
    parser.add_argument("--past-days", type=int, default=30, help="保留多少天前的事件")
    parser.add_argument("--future-days", type=int, default=180, help="保留多少天后的事件")
    parser.add_argument("--tz", default=DEFAULT_TZ, help="时区，默认 Asia/Shanghai")
    parser.add_argument("--cal-name", default="A股打新日历", help="日历名称")
    parser.add_argument("--cal-desc", default="新股申购、缴款、上市提醒", help="日历描述")
    parser.add_argument("--from-csv", type=Path, help="从本地 CSV 读取（离线调试）")
    parser.add_argument("--save-csv", type=Path, help="把原始数据另存为 CSV")
    parser.add_argument("--dump-columns", action="store_true", help="打印列名映射后退出")
    parser.add_argument("--retries", type=int, default=3, help="拉取失败重试次数")
    parser.add_argument("--require-events", action="store_true", help="事件为空时以非零码退出")
    parser.add_argument("--verbose", "-v", action="store_true", help="输出详细日志")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass

    kinds = {k.strip().lower() for k in args.kinds.split(",") if k.strip()}
    unknown = kinds - set(KINDS)
    if unknown:
        print(f"[error] 未知事件类型：{', '.join(sorted(unknown))}", file=sys.stderr)
        return 2

    tz = load_timezone(args.tz)
    today = datetime.now(tz).date()

    # ---- 取数 ----
    if args.from_csv:
        if not args.from_csv.exists():
            print(f"[error] 找不到 CSV：{args.from_csv}", file=sys.stderr)
            return 1
        frame = read_csv(args.from_csv)
        if args.verbose:
            print(f"[info] 从 CSV 读取 {len(frame)} 行：{args.from_csv}")
    else:
        try:
            frame = fetch_dataframe(args.symbol, retries=args.retries, verbose=args.verbose)
        except FetchError as exc:
            print(f"[error] {exc}", file=sys.stderr)
            return 1

    columns = list(frame.columns)
    mapping = resolve_columns(columns)

    if args.dump_columns:
        print(describe_mapping(columns, mapping))
        return 0

    if args.save_csv:
        args.save_csv.parent.mkdir(parents=True, exist_ok=True)
        frame.to_csv(args.save_csv, index=False, encoding="utf-8-sig")
        print(f"[info] 原始数据已保存：{args.save_csv}")

    # ---- 转换 ----
    rows = frame.to_dict("records")
    ipos = build_ipos(rows, mapping)

    window_start = today - timedelta(days=max(args.past_days, 0))
    window_end = today + timedelta(days=max(args.future_days, 0))

    all_events: list[CalEvent] = []
    for ipo in ipos:
        for event in events_for(ipo, tz, kinds):
            if window_start <= event.day <= window_end:
                all_events.append(event)

    all_events.sort(key=lambda e: e.sort_key)

    # ---- 输出 ----
    payload = build_calendar(all_events, tz, args.cal_name, args.cal_desc)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    temp_path = args.output.with_suffix(args.output.suffix + ".tmp")
    temp_path.write_text(payload, encoding="utf-8", newline="")
    temp_path.replace(args.output)

    counts = {kind: 0 for kind in KINDS}
    for event in all_events:
        counts[event.kind] += 1

    print(f"[ok] 数据行 {len(rows)} → 新股 {len(ipos)} 只 → 事件 {len(all_events)} 条")
    print(
        f"     申购 {counts['subscription']} / 缴款 {counts['payment']} / "
        f"上市 {counts['listing']}（窗口 {window_start} ~ {window_end}）"
    )
    print(f"     已写入 {args.output}（{len(payload.encode('utf-8')):,} 字节）")

    if not all_events:
        message = "[warn] 窗口内没有任何事件，请检查数据源或放宽 --past-days/--future-days"
        print(message, file=sys.stderr)
        if args.require_events:
            return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
