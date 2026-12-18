"""Order lifecycle. Callers run mutations inside a single write transaction."""

import hashlib
import json

from flask import g

from .catalog import closed, get_room, quote
from .db import audit, one, rows
from .domain import Period, Problem, integer, required, today

ORDER_VIEW = """
    SELECT o.*, u.username, r.hotel_id, r.name AS room, h.name AS hotel, h.zone
    FROM orders o JOIN rooms r ON r.id=o.room_id
    JOIN hotels h ON h.id=r.hotel_id JOIN users u ON u.id=o.guest_id
"""
TRANSITIONS = {     #状态机表
    "confirm": ({"pending"}, "confirmed"),
    "reject": ({"pending"}, "rejected"),
    "checkin": ({"confirmed"}, "in_house"),
    "checkout": ({"in_house"}, "finished"),
    "cancel": ({"pending", "confirmed"}, "cancelled"),
    "disrupt": ({"pending", "confirmed"}, "cancelled"),
}
ACTIONS = {
    "create": "创建订单",
    "edit": "修改订单",
    "confirm": "确认订单",
    "reject": "拒绝订单",
    "checkin": "办理入住",
    "checkout": "办理退房",
    "cancel": "取消订单",
    "disrupt": "停业或停售处置",
}


def permitted_order(order_id):
    order_id = integer(order_id, "订单编号")
    order = one(ORDER_VIEW + " WHERE o.id=?", (order_id,))
    if not order:
        raise Problem("找不到该订单。", 404)
    user = g.user
    if user["role"] == "guest" and user["id"] == order["guest_id"]:
        return order
    if user["role"] == "staff" and user["hotel_id"] == order["hotel_id"]:
        return order
    raise Problem("无权操作此订单。", 403)


def check_version(order, data):
    """
    乐观锁
    """
    if integer(data.get("version"), "订单版本") != order["version"]:
        raise Problem("订单已变更，请刷新后重试。", 409)


def order_nights(order_id):
    return {
        row["day"]: row["price"]
        for row in rows("SELECT day,price FROM nights WHERE order_id=? ORDER BY day", (order_id,))
    }


def selection(data):
    room = get_room(integer(data.get("room_id"), "房型编号"))
    period = Period.read(data)
    guests = integer(data.get("guests"), "入住人数")
    return room, period, guests


def unique_booking(guest_id, room_id, period, exclude=0):
    existing = one(
        """SELECT id FROM orders WHERE guest_id=? AND room_id=?
           AND start=? AND end=? AND id<>?
           AND state IN ('pending','confirmed','in_house')""",
        (guest_id, room_id, *period.bounds(), exclude),
    )
    if existing:
        raise Problem("已有相同房型和日期的有效预订。", 409)


def inventory_keys(room_id, prices):
    return {(room_id, day) for day in prices}


def change_stock(keys, delta):
    g.db.executemany(
        "UPDATE supply SET used=used+? WHERE room_id=? AND day=?",
        [(delta, room, day) for room, day in sorted(keys)],
    )


def save_nights(order_id, prices):
    g.db.execute("DELETE FROM nights WHERE order_id=?", (order_id,))
    g.db.executemany(
        "INSERT INTO nights VALUES (?,?,?)",
        [(order_id, day, price) for day, price in prices.items()],
    )


def snapshot(order_id):
    order = dict(
        one(
            "SELECT room_id,start,end,guests,state,total,version FROM orders WHERE id=?",
            (order_id,),
        )
    )
    order["nights"] = order_nights(order_id)
    return order


def quote_token(prices):
    """Identify the exact nightly prices shown on the confirmation page."""
    return hashlib.sha256(json.dumps(sorted(prices.items())).encode()).hexdigest()


def verify_quote(data, prices):
    """
    保证用户报价页和实际支付价格一样
    """
    if "quote_token" in data and data["quote_token"] != quote_token(prices):
        raise Problem("逐晚价格已变动，请重新核对报价后提交。", 409)


def create(data):
    """
    下单
    1 解析选择；要求必须有 request_key。
    2 幂等：同一顾客同一 request_key 已有订单时，如果payload相同就直接返回原订单号，不同则报 409。这样双击提交、网络重试不会产生两张订单。
    3 unique_booking 检查重复。
    4 quote 重新核价核库存。
    5 verify_quote 核对顾客确认过的价格。
    6 插入订单（状态 pending，总价是逐晚之和），写 nights，change_stock(+1) 占库存，写审计。
    """
    room, period, guests = selection(data)
    key = required(data, "request_key", "请求编号")
    payload = json.dumps([room["id"], *period.bounds(), guests])
    guest = g.user["id"]
    previous = one(
        "SELECT id,original_payload FROM orders WHERE guest_id=? AND request_key=?",
        (guest, key),
    )
    if previous:
        if previous["original_payload"] != payload:
            raise Problem("同一请求编号对应不同预订内容。", 409)
        return previous["id"]
    unique_booking(guest, room["id"], period)
    prices = quote(room, period, guests)
    verify_quote(data, prices)
    order_id = g.db.execute(
        """INSERT INTO orders
           (guest_id,room_id,start,end,guests,state,total,request_key,original_payload)
           VALUES (?,?,?,?,?,'pending',?,?,?)""",
        (guest, room["id"], *period.bounds(), guests, sum(prices.values()), key, payload),
    ).lastrowid
    save_nights(order_id, prices)
    change_stock(inventory_keys(room["id"], prices), 1)
    audit(guest, room["hotel_id"], "创建订单", "订单", order_id, after=snapshot(order_id))
    return order_id


def edit_quote(order, data):
    check_version(order, data)
    if (
        order["state"] not in {"pending", "confirmed"}
        or today(order["zone"]).isoformat() >= order["start"]
    ):
        raise Problem("只有入住日前的待确认或已确认订单可以修改。", 409)
    room, period, guests = selection(data)
    old_prices = order_nights(order["id"])
    credit = old_prices if room["id"] == order["room_id"] else ()
    unique_booking(g.user["id"], room["id"], period, order["id"])
    prices = quote(room, period, guests, credit)
    return room, period, guests, prices


def edit(order, data):
    """
    改单
    """
    room, period, guests, prices = edit_quote(order, data)
    verify_quote(data, prices)
    before = snapshot(order["id"])
    old = inventory_keys(order["room_id"], before["nights"])
    new = inventory_keys(room["id"], prices)
    change_stock(old - new, -1)
    change_stock(new - old, 1)
    save_nights(order["id"], prices)
    g.db.execute(
        """UPDATE orders SET room_id=?, start=?, end=?, guests=?, state='pending',
           total=?, version=version+1 WHERE id=?""",
        (room["id"], *period.bounds(), guests, sum(prices.values()), order["id"]),
    )
    after = snapshot(order["id"])
    for hotel_id in sorted({order["hotel_id"], room["hotel_id"]}):
        audit(g.user["id"], hotel_id, "修改订单", "订单", order["id"], before, after)


def impacted(order):
    room = get_room(order["room_id"])
    if (
        not room["active"]
        or not room["hotel_active"]
        or closed(room["hotel_id"], Period.read(dict(order)))
    ):
        return True
    return (
        one(
            "SELECT 1 FROM supply WHERE room_id=? AND stopped AND day>=? AND day<?",
            (room["id"], order["start"], order["end"]),
        )
        is not None
    )


def transition(order, action, data):
    """
    整个状态机的执行者，进行角色检查，版本检查...
    """
    role = g.user["role"]
    if action not in TRANSITIONS or (role == "guest") != (action == "cancel"):
        raise Problem("当前角色无权执行此操作。", 403)
    check_version(order, data)
    allowed, target = TRANSITIONS[action]
    if order["state"] not in allowed:
        raise Problem("订单当前状态不允许此操作。", 409)
    reason = data.get("reason", "").strip()
    affected = impacted(order)
    if affected and action in {"confirm", "checkin", "reject"}:
        raise Problem("订单受停售或停业影响，请先处理。", 409)
    if action == "disrupt" or (action == "checkout" and affected):
        if not affected:
            raise Problem("该订单没有受停售或停业影响。", 409)
        reason = required(data, "reason", "联系与处置记录")
        if data.get("contacted") != "1":
            raise Problem("请先联系顾客并确认处置情况。")
    if action == "checkout" and data.get("departed") != "1":
        raise Problem("请确认顾客已实际离店。")
    if action == "checkin":
        day = today(order["zone"]).isoformat()
        if not order["start"] <= day < order["end"]:
            raise Problem("当前日期不在订单住宿区间内。", 409)
    if target in {"rejected", "cancelled", "finished"}:
        change_stock(inventory_keys(order["room_id"], order_nights(order["id"])), -1)
    g.db.execute("UPDATE orders SET state=?,version=version+1 WHERE id=?", (target, order["id"]))
    audit(
        g.user["id"],
        order["hotel_id"],
        ACTIONS[action],
        "订单",
        order["id"],
        {"state": order["state"], "version": order["version"]},
        {"state": target, "version": order["version"] + 1},
        reason,
    )
