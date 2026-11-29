"""Race, retry and rollback checks through real application endpoints.重复请求与幂等、两个线程同时抢最后一间房"""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from threading import Barrier

import pytest

from conftest import post


def shifted(day, offset):
    return (date.fromisoformat(day) + timedelta(days=offset)).isoformat()


def used(db, room, stay):
    return [
        row[0]
        for row in db.execute(
            "SELECT used FROM supply WHERE room_id=? AND day>=? AND day<? ORDER BY day",
            (room, stay["start"], stay["end"]),
        )
    ]


def test_duplicate_requests_and_business_uniqueness(login, stay, db):
    guest = login("guest")
    first = post(guest, "/orders", **stay)
    assert first.status_code == 303
    assert post(guest, "/orders", **stay).location == first.location
    for fields in ({"guests": 1}, {"request_key": "different"}):
        assert post(guest, "/orders", **(stay | fields)).status_code == 409
    assert used(db, 1, stay) == [1, 1]
    assert db.execute("SELECT count(*) FROM audit").fetchone()[0] == 1
    assert post(guest, first.location + "/actions/cancel", version=1).status_code == 303
    assert used(db, 1, stay) == [0, 0]
    assert post(guest, "/orders", **(stay | {"request_key": "new"})).status_code == 303


@pytest.mark.parametrize("same_guest", [False, True])
def test_simultaneous_last_room(login, stay, db, same_guest):
    db.execute("UPDATE supply SET quantity=1 WHERE room_id=1")
    clients = [login("guest"), login("guest" if same_guest else "guest2")]
    barrier = Barrier(2)

    def submit(client):
        barrier.wait(timeout=10)
        return post(client, "/orders", **stay)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(submit, clients))
    expected = [303, 303] if same_guest else [303, 409]
    assert sorted(result.status_code for result in results) == expected
    assert used(db, 1, stay) == [1, 1]
    assert db.execute("SELECT count(*) FROM orders").fetchone()[0] == 1
    assert db.execute("SELECT count(*) FROM audit").fetchone()[0] == 1


def test_overlapping_edit_price_snapshots_and_version(login, stay, db):
    guest, staff = login("guest"), login("staff")
    db.execute("UPDATE supply SET quantity=1,price=10000 WHERE room_id=1")
    url = post(guest, "/orders", **stay).location
    assert post(staff, url + "/actions/confirm", version=1).status_code == 303
    db.execute("UPDATE supply SET price=30000 WHERE room_id=1")
    assert db.execute("SELECT total FROM orders").fetchone()[0] == 20000
    new = stay | {"start": shifted(stay["start"], 1), "end": shifted(stay["end"], 1)}
    assert post(guest, url + "/edit", **new, version=2).status_code == 303
    assert tuple(db.execute("SELECT state,total,version FROM orders").fetchone()) == (
        "pending",
        60000,
        3,
    )
    assert used(db, 1, stay | {"end": new["end"]}) == [0, 1, 1]
    assert post(staff, url + "/actions/confirm", version=2).status_code == 409
    assert post(guest, url + "/edit", **(new | {"room_id": 4}), version=3).status_code == 303
    assert used(db, 1, new) == [0, 0] and used(db, 4, new) == [1, 1]


def test_failed_edit_and_failed_log_preserve_everything(login, stay, db):
    guest = login("guest")
    url = post(guest, "/orders", **stay).location
    db.execute("UPDATE supply SET stopped=1 WHERE room_id=2")
    assert post(guest, url + "/edit", **(stay | {"room_id": 2}), version=1).status_code == 409
    db.execute(
        """CREATE TRIGGER simulate_disk_failure BEFORE INSERT ON audit
           BEGIN SELECT RAISE(ABORT,'write failure'); END"""
    )
    assert post(guest, url + "/edit", **(stay | {"room_id": 3}), version=1).status_code == 409
    assert (
        post(guest, "/orders", **(stay | {"room_id": 3, "request_key": "new"})).status_code == 409
    )
    assert used(db, 1, stay) == [1, 1] and used(db, 3, stay) == [0, 0]
    assert tuple(db.execute("SELECT count(*),room_id,version FROM orders").fetchone()) == (1, 1, 1)
    assert db.execute("SELECT count(*) FROM nights").fetchone()[0] == 2


def test_disruption_requires_contact(login, stay, db):
    guest, staff = login("guest"), login("staff")
    url = post(guest, "/orders", **stay).location
    assert (
        post(staff, url + "/actions/disrupt", version=1, reason="test", contacted=1).status_code
        == 409
    )
    assert (
        post(staff, "/closures", start=stay["start"], end=stay["end"], reason="检修").status_code
        == 303
    )
    assert b"#1" in staff.get("/orders?affected=1").data
    assert post(staff, url + "/actions/confirm", version=1).status_code == 409
    assert post(login("guest2"), "/orders", **stay).status_code == 409
    assert post(staff, url + "/actions/disrupt", version=1, reason="联系顾客").status_code == 400
    assert (
        post(staff, url + "/actions/disrupt", version=1, reason="顾客同意", contacted=1).status_code
        == 303
    )
    assert used(db, 1, stay) == [0, 0]
    assert post(staff, "/closures/1/remove", reason="检修结束").status_code == 303
    assert post(login("guest2"), "/orders", **stay).status_code == 303


def test_lifecycle_local_date_and_disrupted_checkout(app, stay, login, db):
    from datetime import datetime
    from zoneinfo import ZoneInfo

    guest, staff = login("guest"), login("staff")
    url = post(guest, "/orders", **stay).location
    assert post(staff, url + "/actions/checkin", version=1).status_code == 409
    assert post(staff, url + "/actions/confirm", version=1).status_code == 303
    assert post(staff, url + "/actions/checkin", version=2).status_code == 409
    local = datetime.fromisoformat(stay["start"]).replace(tzinfo=ZoneInfo("Asia/Shanghai"))
    app.config["CLOCK"] = lambda: local
    assert post(guest, url + "/edit", **stay, version=2).status_code == 409
    assert post(staff, url + "/actions/checkin", version=2).status_code == 303
    assert used(db, 1, stay) == [1, 1]
    post(staff, "/closures", start=stay["start"], end=stay["end"], reason="检修")
    assert post(guest, url + "/actions/cancel", version=3).status_code == 409
    assert post(staff, url + "/actions/checkout", version=3, departed=1).status_code == 400
    assert (
        post(staff, url + "/actions/checkout", version=3, contacted=1, reason="已安置").status_code
        == 400
    )
    response = post(
        staff, url + "/actions/checkout", version=3, contacted=1, departed=1, reason="已安置"
    )
    assert response.status_code == 303
    assert db.execute("SELECT state FROM orders").fetchone()[0] == "finished"
    assert used(db, 1, stay) == [0, 0]
