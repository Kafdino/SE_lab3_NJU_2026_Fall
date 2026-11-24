"""Public search, data ownership, account lifecycle, stock and reporting."""

from sqlite3 import IntegrityError

import pytest

from conftest import post


def test_combined_search_checks_every_night(app, stay, db):
    client = app.test_client()
    db.execute("UPDATE supply SET price=30000 WHERE room_id=1")
    db.execute("UPDATE supply SET price=50000 WHERE room_id=1 AND day=?", (stay["start"],))
    query = dict(
        start=stay["start"], end=stay["end"], guests=2, city="杭州", room="江景", minimum="200"
    )
    result = client.get("/", query_string=query | {"maximum": "600"})
    assert "800.00" in result.text and "秦淮客舍" not in result.text
    for changes in ({"maximum": 400}, {"guests": 3}, {"hotel": "不存在"}):
        assert "0 个结果" in client.get("/", query_string=query | changes).text
    db.execute("DELETE FROM supply WHERE room_id=1 AND day=?", (stay["start"],))
    assert "0 个结果" in client.get("/", query_string=query).text


def test_ownership_sessions_and_form_tokens(app, login, stay, db):
    guest, other, staff, outsider, admin = (
        login(u) for u in ("guest", "guest2", "staff", "staff2", "admin")
    )
    url = post(guest, "/orders", **stay).location
    assert app.test_client().get("/orders").status_code == 401
    for client in (other, outsider, admin):
        assert client.get(url).status_code == 403
    assert guest.get("/audit").status_code == 403
    assert post(guest, url + "/actions/confirm", version=1).status_code == 403
    assert post(staff, url + "/actions/cancel", version=1).status_code == 403
    assert guest.post(url + "/actions/cancel", data={"version": 1}).status_code == 403
    assert post(outsider, "/inventory", **stay, quantity=5, price="50").status_code == 403
    assert "创建订单" not in outsider.get("/audit").text
    assert "创建订单" in staff.get("/audit").text
    assert "创建订单" in admin.get("/audit?actor=guest&object_id=1").text
    cookie = guest.get_cookie("session").value
    post(guest, "/logout")
    guest.set_cookie("session", cookie)
    assert guest.get("/orders").status_code == 401
    with pytest.raises(IntegrityError):
        db.execute("UPDATE audit SET reason='changed'")


def test_supply_atomic_minimum_and_rejection(login, stay, db):
    guest, staff = login("guest"), login("staff")
    url = post(guest, "/orders", **stay).location
    data = dict(room_id=1, start=stay["start"], end=stay["end"], price="240.15")
    assert post(staff, "/inventory", **data, quantity=0).status_code == 409
    assert post(staff, "/inventory", **data, quantity=5, stopped=1).status_code == 400
    assert post(staff, "/inventory", **data, quantity=3).status_code == 303
    assert (
        db.execute(
            "SELECT price FROM supply WHERE room_id=1 AND day=?", (stay["start"],)
        ).fetchone()[0]
        == 24015
    )
    assert post(staff, url + "/actions/reject", version=1).status_code == 303
    assert post(staff, url + "/actions/reject", version=1).status_code == 409
    assert db.execute("SELECT sum(used) FROM supply").fetchone()[0] == 0


def test_platform_management(login, db):
    admin, staff = login("admin"), login("staff")
    hotel = dict(name="湖畔旅店", city="湖州", zone="Asia/Shanghai", active=1)
    assert post(admin, "/hotels", **hotel).status_code == 303
    assert post(admin, "/hotels", **hotel).status_code == 409
    assert post(admin, "/hotels", **(hotel | {"zone": "Missing/Zone"})).status_code == 400
    account = dict(
        username="new-staff", role="staff", hotel_id=3, active=1, password="test-password"
    )
    assert post(admin, "/accounts", **account).status_code == 303
    account_id = db.execute("SELECT id FROM users WHERE username='new-staff'").fetchone()[0]
    assert account_id
    with staff.session_transaction() as cookie:
        assert cookie.get("token")
    staff_id = db.execute("SELECT id FROM users WHERE username='staff'").fetchone()[0]
    assert (
        post(
            admin, "/accounts", id=staff_id, username="staff", role="staff", hotel_id=1
        ).status_code
        == 303
    )
    assert staff.get("/inventory").status_code == 401
    assert "test-password" not in admin.get("/audit").text
    for url in ("/hotels?id=3", f"/accounts?id={account_id}", "/audit?kind=酒店", "/audit?page=2"):
        assert admin.get(url).status_code == 200


def test_statistics_six_states_and_hotel_scope(login, stay, db):
    guest, staff = login("guest"), login("staff")
    # Room 1 is in the first hotel. Distinct keys simulate six historical orders.
    for offset, state in enumerate(
        ["cancelled", "rejected", "finished", "pending", "confirmed", "in_house"]
    ):
        guest_id = 100 + offset
        db.execute(
            "INSERT INTO users(id,username,password_hash,role) VALUES(?,?,?,'guest')",
            (guest_id, f"sample{offset}", "fixture"),
        )
        db.execute(
            """INSERT INTO orders
               (guest_id,room_id,start,end,guests,state,total,request_key,original_payload)
               VALUES(?,1,?,?,1,?,?,?,'[]')""",
            (
                guest_id,
                stay["start"],
                stay["end"],
                state,
                10000 * (offset - 2) if offset >= 3 else 10000,
                str(offset),
            ),
        )
    post(guest, "/orders", **(stay | {"room_id": 4}))
    result = staff.get("/statistics", query_string={"start": stay["start"], "end": stay["start"]})
    assert "<strong>6</strong>" in result.text and "¥600.00" in result.text
