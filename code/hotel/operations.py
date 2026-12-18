"""Hotel staff inventory, closure, statistics and audit pages."""

import json
from datetime import timedelta

from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from .auth import allow
from .booking import ORDER_VIEW, impacted
from .catalog import default_dates, get_room
from .db import audit, one, rows
from .domain import Period, Problem, cents, integer, iso_day, required

bp = Blueprint("ops", __name__)


def staff_room(raw_id):
    room = get_room(integer(raw_id, "房型编号"))
    if room["hotel_id"] != g.user["hotel_id"]:
        raise Problem("只能维护本酒店的房型。", 403)
    return room


@bp.get("/inventory")
@allow("staff")
def inventory():
    hotel = g.user["hotel_id"]
    rooms = rows("SELECT * FROM rooms WHERE hotel_id=? ORDER BY name", (hotel,))
    defaults = default_dates(g.user["zone"])
    defaults["end"] = (iso_day(defaults["start"]) + timedelta(days=3)).isoformat()
    period = Period.read({**defaults, **request.args.to_dict()})
    supply = rows(
        """SELECT s.*,r.name FROM supply s JOIN rooms r ON r.id=s.room_id
           WHERE r.hotel_id=? AND s.day>=? AND s.day<? ORDER BY s.day,r.name""",
        (hotel, *period.bounds()),
    )
    selected = (
        staff_room(request.args["room_id"])
        if request.args.get("room_id")
        else next(iter(rooms), None)
    )
    return render_template(
        "inventory.html",
        rooms=rooms,
        selected=selected,
        supply=[row for row in supply if selected and row["room_id"] == selected["id"]],
        period=period,
    )


@bp.get("/closures")
@allow("staff")
def closures():
    hotel = g.user["hotel_id"]
    rooms = rows("SELECT * FROM rooms WHERE hotel_id=? ORDER BY name", (hotel,))
    intervals = rows("SELECT * FROM closures WHERE hotel_id=? ORDER BY start", (hotel,))
    orders = rows(
        ORDER_VIEW
        + " WHERE r.hotel_id=? AND o.state IN ('pending','confirmed','in_house') ORDER BY o.id",
        (hotel,),
    )
    return render_template(
        "closures.html",
        rooms=rooms,
        closures=intervals,
        period=Period.read(default_dates(g.user["zone"])),
        orders=[o for o in orders if impacted(o)],
    )


@bp.post("/room-sales")
@allow("staff")
def room_sales():
    room = staff_room(request.form.get("room_id"))
    period = Period.read(request.form)
    reason = required(request.form, "reason", "设置原因")
    stopped = int(request.form.get("mode") == "stop")
    if request.form.get("mode") not in {"stop", "resume"}:
        raise Problem("请选择停售或恢复销售。")
    old = rows(
        "SELECT day,stopped FROM supply WHERE room_id=? AND day>=? AND day<? ORDER BY day",
        (room["id"], *period.bounds()),
    )
    if len(old) != (period.end - period.start).days:
        raise Problem("部分日期还没有房态，请先在库存页建立供给。", 409)
    g.db.execute(
        "UPDATE supply SET stopped=? WHERE room_id=? AND day>=? AND day<?",
        (stopped, room["id"], *period.bounds()),
    )
    audit(
        g.user["id"],
        room["hotel_id"],
        "房型停售" if stopped else "恢复销售",
        "房型",
        room["id"],
        [dict(row) for row in old],
        {"start": str(period.start), "end": str(period.end), "stopped": stopped},
        reason,
    )
    flash("房型销售状态已更新。")
    return redirect(url_for("ops.closures"), 303)


@bp.post("/rooms")
@allow("staff")
def save_room():
    data = request.form
    hotel = g.user["hotel_id"]
    name = required(data, "name", "房型名称")
    capacity = integer(data.get("capacity"), "最大入住人数")
    active = int(data.get("active") == "1")
    before = None
    if data.get("id"):
        room = staff_room(data["id"])
        key = room["id"]
        before = {
            field: room[field] for field in ("name", "capacity", "active", "description", "bed")
        }
        g.db.execute(
            "UPDATE rooms SET name=?, capacity=?, active=? WHERE id=?",
            (name, capacity, active, key),
        )
    else:
        key = g.db.execute(
            "INSERT INTO rooms (hotel_id,name,capacity,active) VALUES (?,?,?,?)",
            (hotel, name, capacity, active),
        ).lastrowid
    description = data.get("description", "").strip()
    bed = data.get("bed", "").strip()
    g.db.execute("UPDATE rooms SET description=?,bed=? WHERE id=?", (description, bed, key))
    audit(
        g.user["id"],
        hotel,
        "维护房型",
        "房型",
        key,
        before,
        {
            "name": name,
            "capacity": capacity,
            "active": active,
            "description": description,
            "bed": bed,
        },
        data.get("reason", ""),
    )
    flash("房型已保存。")
    return redirect(
        url_for(
            "ops.inventory",
            room_id=key,
            start=request.args.get("start"),
            end=request.args.get("end"),
        ),
        303,
    )


@bp.post("/inventory")
@allow("staff")
def save_supply():
    """
    按区间或单日设置每日库存和价格
    两个保护：新总房量不能小于已占用量；单日编辑时带着 original（数量/占用/价格/停售拼成的字符串）做乐观并发检查
    """
    data = request.form
    room = staff_room(data.get("room_id"))
    single_day = data.get("day")
    if single_day:
        day = iso_day(single_day)
        if day == day.max:
            raise Problem("该日期不能作为住宿日。")
        period = Period(day, day + timedelta(days=1))
    else:
        period = Period.read(data)
    quantity = integer(data.get("quantity"), "总房量", 0)
    price = cents(data.get("price"))
    stopped = int(data.get("stopped") == "1")
    reason = required(data, "reason", "停售原因") if stopped else data.get("reason", "")
    old = rows(
        "SELECT * FROM supply WHERE room_id=? AND day>=? AND day<? ORDER BY day",
        (room["id"], *period.bounds()),
    )
    if single_day:
        current = (
            "/".join(str(old[0][k]) for k in ("quantity", "used", "price", "stopped"))
            if old
            else None
        )
        if current != data.get("original"):
            raise Problem("该日房态已变更，请刷新后再编辑。", 409)
    if any(night["used"] > quantity for night in old):
        raise Problem("新总房量小于已占用量，整段房态均保留原值。", 409)
    g.db.executemany(
        """INSERT INTO supply (room_id,day,quantity,price,stopped) VALUES (?,?,?,?,?)
           ON CONFLICT (room_id,day) DO UPDATE SET
           quantity=excluded.quantity,price=excluded.price,stopped=excluded.stopped""",
        ((room["id"], day, quantity, price, stopped) for day in period.days()),
    )
    audit(
        g.user["id"],
        room["hotel_id"],
        "调整每日供给",
        "房型",
        room["id"],
        [dict(night) for night in old],
        {
            "start": period.start.isoformat(),
            "end": period.end.isoformat(),
            "quantity": quantity,
            "price": price,
            "stopped": stopped,
        },
        reason,
    )
    flash("已保存整段房态。")
    return redirect(
        url_for("ops.inventory", room_id=room["id"], start=period.start, end=period.end), 303
    )


@bp.post("/inventory/days")
@allow("staff")
def save_days():
    """
    库存页"逐日表格"的批量保存
    任何一行出错会抛 Problem，整次请求回滚
    """
    data = request.form
    room = staff_room(data.get("room_id"))
    period = Period.read(data)
    changed = 0
    for day in dict.fromkeys(data.getlist("day")):
        if not period.start <= iso_day(day) < period.end:
            raise Problem("住宿日超出编辑区间。")
        quantity = integer(data.get(f"quantity_{day}"), "总房量", 0)
        price = cents(data.get(f"price_{day}"))
        stopped = int(data.get(f"stop_{day}") == "1")
        old = one(
            "SELECT quantity,used,price,stopped FROM supply WHERE room_id=? AND day=?",
            (room["id"], day),
        )
        if not old:
            raise Problem(f"{day} 的房态已变更，请重新查询。", 409)
        original = data.get(f"original_{day}", "").split("/")
        if len(original) == 4 and [str(quantity), str(price), str(stopped)] == [
            original[0],
            original[2],
            original[3],
        ]:
            continue
        if original != [str(value) for value in old]:
            raise Problem(f"{day} 的房态已变更，本次修改未保存，请重新查询。", 409)
        if quantity < old["used"]:
            raise Problem(f"{day} 已占用 {old['used']} 间，总量不能更低。", 409)
        reason = (
            required(data, "reason", "停售原因")
            if stopped and not old["stopped"]
            else data.get("reason", "")
        )
        g.db.execute(
            "UPDATE supply SET quantity=?,price=?,stopped=? WHERE room_id=? AND day=?",
            (quantity, price, stopped, room["id"], day),
        )
        audit(
            g.user["id"],
            room["hotel_id"],
            "调整每日供给",
            "房型",
            room["id"],
            {"day": day, **dict(old)},
            {
                "day": day,
                "quantity": quantity,
                "used": old["used"],
                "price": price,
                "stopped": stopped,
            },
            reason,
        )
        changed += 1
    flash(f"已保存 {changed} 个住宿日的变更。" if changed else "房态没有变化。")
    return redirect(
        url_for("ops.inventory", room_id=room["id"], start=period.start, end=period.end), 303
    )


@bp.post("/closures")
@allow("staff")
def add_closure():
    period = Period.read(request.form)
    reason = required(request.form, "reason", "停业原因")
    hotel = g.user["hotel_id"]
    key = g.db.execute(
        "INSERT INTO closures (hotel_id,start,end,reason) VALUES (?,?,?,?)",
        (hotel, *period.bounds(), reason),
    ).lastrowid
    audit(
        g.user["id"],
        hotel,
        "设置停业",
        "停业区间",
        key,
        after={"start": request.form["start"], "end": request.form["end"]},
        reason=reason,
    )
    flash("停业区间已生效，请逐单联系受影响的顾客。")
    return redirect(url_for("ops.closures"), 303)


@bp.post("/closures/<int:key>/remove")
@allow("staff")
def remove_closure(key):
    key = integer(key, "停业记录编号")
    hotel = g.user["hotel_id"]
    old = one("SELECT * FROM closures WHERE id=? AND hotel_id=?", (key, hotel))
    if not old:
        raise Problem("找不到本酒店的此项停业记录。", 404)
    reason = required(request.form, "reason", "恢复原因")
    g.db.execute("DELETE FROM closures WHERE id=?", (key,))
    audit(g.user["id"], hotel, "解除停业", "停业区间", key, before=dict(old), reason=reason)
    flash("此停业区间已解除。")
    return redirect(url_for("ops.closures"), 303)


@bp.get("/statistics")
@allow("staff")
def statistics():
    data = {**default_dates(g.user["zone"]), **request.args.to_dict()}
    start, end = iso_day(data["start"]), iso_day(data["end"])
    if end < start:
        raise Problem("结束日期不能早于开始日期。")
    result = rows(
        """SELECT state,count(*) AS amount,sum(total) AS value FROM orders o
           JOIN rooms r ON r.id=o.room_id WHERE r.hotel_id=? AND o.start BETWEEN ? AND ?
           GROUP BY state""",
        (g.user["hotel_id"], start.isoformat(), end.isoformat()),
    )
    count = sum(row["amount"] for row in result)
    revenue = sum(
        row["value"] for row in result if row["state"] in {"pending", "confirmed", "in_house"}
    )
    return render_template(
        "statistics.html",
        result={row["state"]: row for row in result},
        count=count,
        revenue=revenue,
        data=data,
    )


@bp.get("/audit")
@allow("staff", "admin")
def journal():
    data = request.args
    clauses = ["1=1"]
    params = []
    if g.user["role"] == "staff":
        clauses.append("a.hotel_id=?")
        params.append(g.user["hotel_id"])
    for key, column in (("actor", "u.username"), ("kind", "a.object_type"), ("action", "a.action")):
        if data.get(key):
            clauses.append(f"instr({column},?)>0")
            params.append(data[key])
    if data.get("object_id"):
        clauses.append("a.object_id=?")
        params.append(integer(data["object_id"], "对象编号"))
    for key, op in (("start", ">="), ("end", "<=")):
        if data.get(key):
            clauses.append(f"substr(a.time,1,10){op}?")
            params.append(iso_day(data[key]).isoformat())
    page = integer(data.get("page", "1"), "页码")
    items = rows(
        """SELECT a.*,u.username FROM audit a JOIN users u ON u.id=a.actor WHERE """
        + " AND ".join(clauses)
        + " ORDER BY a.id DESC LIMIT 51 OFFSET ?",
        (*params, (page - 1) * 50),
    )
    filters = data.to_dict()
    filters.pop("page", None)
    shown = items[:50]
    filters.pop("entry", None)
    selected = next(iter(shown), None)
    if data.get("entry"):
        key = integer(data["entry"], "日志编号")
        selected = next((item for item in shown if item["id"] == key), None)
    changes = []
    if selected:
        before = json.loads(selected["before_value"])
        after = json.loads(selected["after_value"])
        if isinstance(before, (dict, type(None))) and isinstance(after, (dict, type(None))):
            before, after = before or {}, after or {}
            changes = [
                (k, before.get(k), after.get(k)) for k in sorted(before.keys() | after.keys())
            ]
        else:
            changes = [("记录", before, after)]
    return render_template(
        "audit.html",
        items=shown,
        more=len(items) > 50,
        page=page,
        filters=filters,
        selected=selected,
        changes=changes,
    )
