"""Regressions for input conversion and hotel-local dates."""
import re
from datetime import datetime, timezone

import pytest

from conftest import post
from hotel.domain import Period, Problem, cents


def test_departure_excluded():
    period = Period.read({"start": "2028-02-29", "end": "2028-03-01"})
    assert list(period.days()) == ["2028-02-29"]


def test_exact_cents():
    assert cents("1.2300") == 123
    assert cents("99999999") == 9999999900
    for price in ("0.001", "1." + "0" * 28 + "1"):
        with pytest.raises(Problem):
            cents(price)


def test_large_order_id(login):
    key = 2**63
    assert login("guest").get(f"/orders/{key}").status_code == 400


def test_large_closure_id(login):
    key = 2**63
    assert post(login("staff"), f"/closures/{key}/remove", reason="结束").status_code == 400


@pytest.mark.parametrize("path", ["/inventory", "/closures", "/statistics"])
def test_staff_default_date_is_local(app, login, db, path):
    app.config["CLOCK"] = lambda: datetime(2026, 12, 18, 18, tzinfo=timezone.utc)
    db.execute("UPDATE hotels SET zone='UTC' WHERE id=1")
    page = login("staff").get(path)
    assert page.status_code == 200
    assert set(re.findall(r'name="start" value="([^"]+)"', page.text)) == {"2026-12-18"}
