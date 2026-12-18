"""Two customers see the same two nights before the first customer books."""
import re

from conftest import post


def test_last_room_and_stale_confirmation(login, db, stay):
    a, b = login("guest"), login("guest2")
    filters = {key: stay[key] for key in ("start", "end", "guests")}
    db.execute("UPDATE supply SET quantity=1 WHERE room_id=1 AND day>=? AND day<?",
               (stay["start"], stay["end"]))
    name = db.execute("SELECT name FROM rooms WHERE id=1").fetchone()[0]
    selection = dict(filters, room_id=1)

    def preview(client):
        page = client.get("/reserve", query_string=selection)
        assert page.status_code == 200
        return {**selection, **dict(re.findall(
            r'name="(request_key|quote_token)" value="([^"]+)"', page.text
        ))}

    def search():
        page = b.get("/", query_string=dict(filters, room_match="exact", room=name))
        assert page.status_code == 200
        return name in page.text, 'data-room-id="1"' in page.text

    assert search() == (True, True)
    first, stale = preview(a), preview(b)
    assert first.keys() == stale.keys() == selection.keys() | {"request_key", "quote_token"}
    booked = post(a, "/orders", **first)
    after = search()
    reserve = b.get("/reserve", query_string=selection)
    retry = post(b, "/orders", **stale)
    used = [r[0] for r in db.execute(
        "SELECT used FROM supply WHERE room_id=1 AND day>=? AND day<? ORDER BY day",
        (stay["start"], stay["end"]),
    )]
    orders = db.execute("SELECT count(*) FROM orders").fetchone()[0]
    print("A POST", booked.status_code, "B search", after, "B GET", reserve.status_code,
          "B POST", retry.status_code, "used", used, "orders", orders)
    assert booked.status_code == 303
    assert after == (False, False)
    assert reserve.status_code == retry.status_code == 409
    assert "不可订" in retry.text
    assert used == [1, 1] and orders == 1
