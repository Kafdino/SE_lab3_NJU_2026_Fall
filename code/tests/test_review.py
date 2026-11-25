"""Regressions for quoted prices, previous stock pages and atomic saves."""

import re

import pytest

from conftest import post


def captured_prices(page):
    assert page.status_code == 200
    return re.search(r'name="quote_token" value="([a-f0-9]+)"', page.text)[1]


def test_quote_change_requires_fresh_confirmation(login, db, stay):
    guest = login("guest")
    token = captured_prices(guest.get("/reserve", query_string=stay))
    db.execute("UPDATE supply SET price=price+100 WHERE room_id=1 AND day=?", (stay["start"],))
    assert post(guest, "/orders", **stay, quote_token=token).status_code == 409
    assert db.execute("SELECT count(*) FROM orders").fetchone()[0] == 0
    fresh = captured_prices(guest.get("/reserve", query_string=stay))
    order = post(guest, "/orders", **stay, quote_token=fresh).location
    proposal = stay | {"room_id": 2, "version": 1}
    preview = guest.get(order + "/quote", query_string=proposal)
    assert "价差" in preview.text
    token = captured_prices(preview)
    db.execute("UPDATE supply SET price=price+200 WHERE room_id=2")
    assert post(guest, order + "/edit", **proposal, quote_token=token).status_code == 409
    assert tuple(db.execute("SELECT room_id,version FROM orders").fetchone()) == (1, 1)
    fresh = captured_prices(guest.get(order + "/quote", query_string=proposal))
    assert post(guest, order + "/edit", **proposal, quote_token=fresh).status_code == 303


def test_daily_stock_conflict_and_disruption_cannot_be_bypassed(login, db, stay):
    staff, guest = login("staff"), login("guest")
    night = db.execute(
        "SELECT quantity,used,price,stopped FROM supply WHERE room_id=1 AND day=?", (stay["start"],)
    ).fetchone()
    data = dict(
        day=stay["start"], room_id=1, quantity=2, price="500", original="/".join(map(str, night))
    )
    order = post(guest, "/orders", **stay).location
    assert post(staff, "/inventory", **data).status_code == 409
    data.update(original=f"{night[0]}/1/{night[2]}/0", stopped=1, reason="检修")
    assert post(staff, "/inventory", **data).status_code == 303
    assert post(staff, order + "/actions/reject", version=1).status_code == 409
    assert (
        post(
            staff, order + "/actions/disrupt", version=1, reason="已经联系", contacted=1
        ).status_code
        == 303
    )


@pytest.mark.parametrize("operation", ["create", "edit", "cancel"])
@pytest.mark.parametrize("fault_table", ["orders", "supply", "audit"])
def test_each_write_failure_rolls_back_all_business_tables(login, db, stay, operation, fault_table):
    guest = login("guest")
    url = "/orders"
    payload = stay.copy()
    if operation != "create":
        order = post(guest, url, **stay).location
        url = order + ("/edit" if operation == "edit" else "/actions/cancel")
        payload.update(version=1, room_id=2)

    def stored():
        return [
            [tuple(row) for row in db.execute(f"SELECT * FROM {table} ORDER BY rowid")]
            for table in ("orders", "supply", "nights", "audit")
        ]

    before = stored()
    event = (
        "INSERT"
        if fault_table == "audit" or (fault_table == "orders" and operation == "create")
        else "UPDATE"
    )
    db.execute(
        f"""CREATE TRIGGER write_failure BEFORE {event} ON {fault_table}
                   BEGIN SELECT RAISE(ABORT,'simulated write failure'); END"""
    )
    assert post(guest, url, **payload).status_code == 409
    assert stored() == before
    db.execute("DROP TRIGGER write_failure")
    assert post(guest, url, **payload).status_code == 303


def test_anonymous_room_selection_survives_login(app, stay):
    from urllib.parse import urlencode

    client = app.test_client()
    client.get("/login")
    query = {key: stay[key] for key in ("room_id", "start", "end", "guests")}
    path = "/login?" + urlencode(query)
    failed = post(client, path, username="guest", password="wrong")
    assert failed.status_code == 401 and 'role="alert"' in failed.text
    ok = post(client, path, username="guest", password="HotelDemo123")
    assert ok.status_code == 303 and ok.location.startswith("/reserve?")
    assert captured_prices(client.get(ok.location))


def test_literal_user_content_and_previous_database(app, db, login):
    from hotel import create_app

    admin = login("admin")
    value = "O'Brien <测试>"
    assert (
        post(
            admin,
            "/hotels",
            name=value,
            city="南京",
            zone="Asia/Shanghai",
            address="江南路",
            active=1,
        ).status_code
        == 303
    )
    page = admin.get("/hotels")
    assert "&lt;测试&gt;" in page.text and value not in page.text
    assert admin.get("/", query_string={"hotel": value}).status_code == 200
    for table, column in (
        ("hotels", "address"),
        ("rooms", "description"),
        ("users", "display_name"),
    ):
        db.execute(f"ALTER TABLE {table} DROP COLUMN {column}")
    create_app(app.config["DATABASE"])
    for table, column in (
        ("hotels", "address"),
        ("rooms", "description"),
        ("users", "display_name"),
    ):
        assert column in {row["name"] for row in db.execute(f"PRAGMA table_info({table})")}
    assert db.execute("SELECT count(*) FROM hotels").fetchone()[0] == 3


def test_last_room_removed_from_search_and_choices_then_restored(login, app, db, stay):
    guest = login("guest")
    public = app.test_client()
    name = db.execute("SELECT name FROM rooms WHERE id=1").fetchone()[0]
    db.execute("UPDATE supply SET quantity=1 WHERE room_id=1")
    filters = {key: stay[key] for key in ("start", "end", "guests")}
    filters.update(room_match="exact", room=name)

    def visible():
        html = public.get("/", query_string=filters).text
        return f">{name}</option>" in html, 'data-room-id="1"' in html

    assert visible() == (True, True)
    order = post(guest, "/orders", **stay).location
    assert visible() == (False, False)
    assert post(guest, order + "/actions/cancel", version=1).status_code == 303
    assert visible() == (True, True)


def test_multiday_draft_conflict_rolls_back_earlier_row(login, db, stay):
    from datetime import date, timedelta

    staff = login("staff")
    first = stay["start"]
    second = (date.fromisoformat(first) + timedelta(days=1)).isoformat()
    db.execute("UPDATE supply SET quantity=5,price=10000 WHERE room_id=1")
    fields = dict(room_id=1, start=first, end=stay["end"], day=[first, second])
    for day in fields["day"]:
        fields.update(
            {f"original_{day}": "5/0/10000/0", f"price_{day}": "120", f"quantity_{day}": "4"}
        )
    db.execute("UPDATE supply SET quantity=6 WHERE room_id=1 AND day=?", (second,))
    assert post(staff, "/inventory/days", **fields).status_code == 409
    assert tuple(
        db.execute(
            "SELECT quantity,price FROM supply WHERE room_id=1 AND day=?", (first,)
        ).fetchone()
    ) == (5, 10000)
    fields[f"original_{second}"] = "6/0/10000/0"
    assert post(staff, "/inventory/days", **fields).status_code == 303
    assert (
        db.execute(
            "SELECT count(*) FROM supply WHERE room_id=1 AND quantity=4 AND price=12000"
        ).fetchone()[0]
        == 2
    )
