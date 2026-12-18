"""Room search and booking quotes share the same nightly availability rules.查房和报价"""

import json
from collections import defaultdict
from datetime import timedelta

from flask import Blueprint, render_template, request

from .db import one, rows
from .domain import Period, Problem, cents, integer, today

bp = Blueprint("public", __name__)
ROOMS = """
    SELECT r.id, r.hotel_id, r.name, r.capacity, r.active, r.description, r.bed,
           h.name AS hotel, h.city, h.address, h.zone, h.active AS hotel_active
    FROM rooms r JOIN hotels h ON h.id=r.hotel_id
"""


def get_room(room_id):
    room = one(ROOMS + " WHERE r.id=?", (room_id,))
    if room is None:
        raise Problem("找不到该房型。", 404)
    return room


def closed(hotel_id, period):
    start, end = period.bounds()
    return (
        one(
            "SELECT id FROM closures WHERE hotel_id=? AND start<? AND end>?",
            (hotel_id, end, start),
        )
        is not None
    )


def nightly_quote(room, period, guests, supply, credit=()):
    """Return None when even one night is unavailable; end is exclusive."""
    if (
        not room["active"]
        or not room["hotel_active"]
        or guests > room["capacity"]
        or period.start < today(room["zone"])
        or len(supply) != (period.end - period.start).days
    ):
        return None
    for night in supply:
        available = night["quantity"] - night["used"] + (night["day"] in credit)
        if night["stopped"] or available < 1:
            return None
    return {night["day"]: night["price"] for night in supply}


def quote(room, period, guests, credit=()):
    supply = rows(
        "SELECT * FROM supply WHERE room_id=? AND day>=? AND day<? ORDER BY day",
        (room["id"], *period.bounds()),
    )
    prices = nightly_quote(room, period, guests, supply, credit)
    if not prices or closed(room["hotel_id"], period):
        raise Problem("所选房型在该时段不可订，请重新查询。", 409)
    return prices


def search_rooms(data, period, guests):
    minimum = cents(data["minimum"]) if data.get("minimum") else 0
    maximum = cents(data["maximum"]) if data.get("maximum") else None
    if maximum is not None and maximum < minimum:
        raise Problem("最高价须大于或等于最低价。")
    start, end = period.bounds()
    rooms = rows(
        ROOMS
        + """ WHERE r.active AND h.active AND r.capacity>=?
              AND instr(h.city,?) AND instr(h.name,?) AND instr(r.name,?)
              AND NOT EXISTS (SELECT 1 FROM closures c WHERE c.hotel_id=h.id
                              AND c.start<? AND c.end>?)
              ORDER BY h.city,h.name,r.name""",
        (guests, data.get("city", ""), data.get("hotel", ""), data.get("room", ""), end, start),
    )
    if not rooms:
        return []
    supply = defaultdict(list)
    # Fetch nights for matching rooms only, using the (room_id, day) primary key.
    for night in rows(
        """SELECT * FROM supply WHERE room_id IN (SELECT value FROM json_each(?))
           AND day>=? AND day<? ORDER BY room_id,day""",
        (json.dumps([room["id"] for room in rooms]), start, end),
    ):
        supply[night["room_id"]].append(night)
    results = []
    for room in rooms:
        prices = nightly_quote(room, period, guests, supply[room["id"]])
        if prices and min(prices.values()) >= minimum:
            if maximum is None or max(prices.values()) <= maximum:
                results.append((room, prices, sum(prices.values())))
    return results


def default_dates(zone="Asia/Shanghai"):
    start = today(zone)
    return {"start": start.isoformat(), "end": (start + timedelta(days=1)).isoformat()}


@bp.get("/")
def search():
    data = {**default_dates(), "guests": "1", **request.args.to_dict()}
    period = Period.read(data)
    guests = integer(data["guests"], "人数")
    available = search_rooms({**data, "room": ""}, period, guests)
    options = sorted({room["name"] for room, _, _ in available})
    selected = data.get("room", "")
    cleared = False
    if data.get("room_match") == "exact":
        # A previous selection may have sold out between two searches.
        if selected and selected not in options:
            selected = data["room"] = ""
            cleared = True
        results = [item for item in available if not selected or selected == item[0]["name"]]
    else:
        results = [item for item in available if selected in item[0]["name"]]
    return render_template(
        "search.html", data=data, options=options, results=results, cleared=cleared
    )
