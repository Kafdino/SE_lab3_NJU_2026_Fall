"""Shared input types, business errors and presentation labels."""
#输入校验、时间和金额
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from flask import current_app


class Problem(Exception):
    """Expected input, permission or business conflict shown to the user."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


ROLES = {"guest": "顾客", "staff": "酒店工作人员", "admin": "平台管理员"}
STATES = {
    "pending": "待确认",
    "confirmed": "已确认",
    "rejected": "已拒绝",
    "cancelled": "已取消",
    "in_house": "已入住",
    "finished": "已退房",
}


def required(data, key, label):
    value = data.get(key, "").strip()
    if not value:
        raise Problem(f"请填写{label}。")
    return value


def integer(value, label, minimum=1):
    """
    转整数，并限制范围到 2147483647，防止超大数导致数据库问题。
    """
    try:
        number = int(value)
    except (ValueError, TypeError):
        raise Problem(f"{label}应为整数。") from None
    if not minimum <= number <= 2_147_483_647:
        raise Problem(f"{label}超出有效范围（最小为 {minimum}）。")
    return number


def cents(value):
    """Use integer cents in all snapshots and aggregates."""
    try:
        price = Decimal(value)
        if not price.is_finite() or not 0 <= price <= 99_999_999:
            raise ValueError
        # Multiplication can round away a fractional cent. Compare with the original.
        scaled = int(price * 100)
        if Decimal(scaled) / 100 != price:
            raise ValueError
        return scaled
    except (ValueError, InvalidOperation, TypeError):
        raise Problem("请输入非负金额，最多两位小数。") from None


def money(value):
    return f"{value // 100:,}.{value % 100:02d}"


def zone(name):
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        raise Problem("请输入有效的 IANA 时区，如 Asia/Shanghai。") from None


def today(name):
    clock = current_app.config.get("CLOCK")
    return (clock() if clock else datetime.now(zone(name))).astimezone(zone(name)).date()


def iso_day(raw):
    try:
        result = date.fromisoformat(raw)
        if result.isoformat() != raw:
            raise ValueError
        return result
    except (TypeError, ValueError):
        raise Problem("日期格式应为 YYYY-MM-DD。") from None


@dataclass(frozen=True)
class Period:
    start: date
    end: date

    @classmethod
    def read(cls, data):
        start = iso_day(data.get("start"))
        end = iso_day(data.get("end"))
        if end <= start:
            raise Problem("结束日期须晚于开始日期。")
        return cls(start, end)

    def bounds(self):
        return self.start.isoformat(), self.end.isoformat()

    def days(self):
        for offset in range((self.end - self.start).days):
            yield (self.start + timedelta(days=offset)).isoformat()
