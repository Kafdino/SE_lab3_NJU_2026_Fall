"""One row per night, in the order supplied by the query."""
from datetime import date, datetime, timezone

import pytest
from flask import Flask

from hotel.catalog import nightly_quote
from hotel.domain import Period

DAYS = ("2026-12-18", "2026-12-19")
PRICES = dict(zip(DAYS, (12000, 15000)))
CASES = {
    "two-nights": ({}, PRICES),
    "last-room": (dict(used=(0, 1)), PRICES),
    "full-first": (dict(used=(2, 0)), None),
    "full-last": (dict(used=(0, 2)), None),
    "no-stock": (dict(quantity=0), None),
    "missing-last": (dict(missing=True), None),
    "stopped": (dict(stopped=True), None),
    "room-off": (dict(active=False), None),
    "hotel-off": (dict(hotel_active=False), None),
    "over-capacity": (dict(guests=3), None),
    "past": (dict(today=19), None),
    "own-night": (dict(used=(0, 2), credit=[DAYS[1]]), PRICES),
    "other-night": (dict(used=(0, 2), credit=[DAYS[0]]), None),
    "stopped-own": (dict(used=(0, 2), credit=[DAYS[1]], stopped=True), None),
}


@pytest.mark.parametrize("case", CASES)
def test_nightly_quote(case):
    options, expected = CASES[case]
    app = Flask(__name__)
    app.config["CLOCK"] = lambda: datetime(2026, 12, options.get("today", 18), tzinfo=timezone.utc)
    period = Period(date(2026, 12, 18), date(2026, 12, 20))
    room = dict(active=options.get("active", True), hotel_active=options.get("hotel_active", True),
                capacity=2, zone="Asia/Shanghai")
    supply = [dict(day=day, price=PRICES[day], quantity=2, used=used, stopped=False)
              for day, used in zip(DAYS, options.get("used", (0, 0)))]
    supply[1].update(quantity=options.get("quantity", 2), stopped=options.get("stopped", False))
    if options.get("missing"):
        supply.pop()
    with app.app_context():
        actual = nightly_quote(room, period, options.get("guests", 2),
                               supply, options.get("credit", ()))
    print(case, "expected", expected, "actual", actual)
    assert actual == expected
