"""Platform administration preserves identities that have business history."""

from flask import Blueprint, flash, g, redirect, render_template, request, url_for
from werkzeug.security import generate_password_hash

from .auth import allow
from .db import audit, one, rows
from .domain import ROLES, Problem, integer, required, zone

bp = Blueprint("manage", __name__)


def by_id(table, raw):
    """
    按 id 取记录，找不到抛 404。表名用 f-string 拼接，但只由本文件两个内部调用传入，不接受用户输入，以保证安全
    """
    key = integer(raw, "编号")
    # The table name is supplied only by the two management views.
    record = one(f"SELECT * FROM {table} WHERE id=?", (key,))
    if not record:
        raise Problem("记录不存在。", 404)
    return record


@bp.get("/hotels")
@allow("admin")
def hotels():
    items = rows(
        "SELECT * FROM hotels WHERE instr(name,?) ORDER BY city,name", (request.args.get("q", ""),)
    )
    selected = by_id("hotels", request.args["id"]) if request.args.get("id") else None
    return render_template("hotels.html", items=items, selected=selected)


@bp.post("/hotels")
@allow("admin")
def save_hotel():
    data = request.form
    name = required(data, "name", "酒店名称")
    city = required(data, "city", "城市")
    timezone = zone(required(data, "zone", "酒店时区")).key
    active = int(data.get("active") == "1")
    fields = (name, city, timezone, active)
    before = None
    if data.get("id"):
        before = dict(by_id("hotels", data["id"]))
        key = before["id"]
        g.db.execute("UPDATE hotels SET name=?,city=?,zone=?,active=? WHERE id=?", (*fields, key))
    else:
        key = g.db.execute(
            "INSERT INTO hotels (name,city,zone,active) VALUES (?,?,?,?)", fields
        ).lastrowid
    g.db.execute("UPDATE hotels SET address=? WHERE id=?", (data.get("address", "").strip(), key))
    audit(
        g.user["id"],
        key,
        "维护酒店",
        "酒店",
        key,
        before,
        dict(by_id("hotels", key)),
        data.get("reason", ""),
    )
    flash("酒店资料已保存。")
    return redirect(url_for("manage.hotels"), 303)


@bp.get("/accounts")
@allow("admin")
def accounts():
    """
    规则：
    角色必须合法；
    员工必须选酒店，其他角色的酒店强制为 None；
    新账号必须设密码；
    管理员不能停用自己，也不能取消自己的管理员身份（防止把自己锁在系统外）；
    改了密码、角色、酒店或启用状态，就删除该账号所有会话，对方立即下线。
    """
    items = rows(
        """SELECT u.id,u.username,u.display_name,u.role,u.active,h.name AS hotel FROM users u
           LEFT JOIN hotels h ON h.id=u.hotel_id
           WHERE instr(u.username,?) OR instr(u.display_name,?) ORDER BY u.id""",
        (request.args.get("q", ""), request.args.get("q", "")),
    )
    selected = by_id("users", request.args["id"]) if request.args.get("id") else None
    return render_template(
        "accounts.html",
        items=items,
        selected=selected,
        hotels=rows("SELECT id,name FROM hotels ORDER BY name"),
    )


def account_snapshot(user):
    return {key: user[key] for key in ("username", "display_name", "role", "hotel_id", "active")}


@bp.post("/accounts")
@allow("admin")
def save_account():
    data = request.form
    username = required(data, "username", "账号")
    role = data.get("role")
    if role not in ROLES:
        raise Problem("请选择有效角色。")
    hotel = by_id("hotels", data.get("hotel_id"))["id"] if role == "staff" else None
    active = int(data.get("active") == "1")
    password = data.get("password", "")
    old = by_id("users", data["id"]) if data.get("id") else None
    if old and old["id"] == g.user["id"] and (not active or role != "admin"):
        raise Problem("当前管理员不能停用自己的账号或移除自己的管理权限。", 409)
    if not old and not password:
        raise Problem("新账号需要设置密码。")
    fields = (username, role, hotel, active)
    if old:
        key = old["id"]
        g.db.execute(
            "UPDATE users SET username=?,role=?,hotel_id=?,active=? WHERE id=?", (*fields, key)
        )
        if password:
            g.db.execute(
                "UPDATE users SET password_hash=? WHERE id=?",
                (generate_password_hash(password), key),
            )
        if password or (role, hotel, active) != (old["role"], old["hotel_id"], old["active"]):
            g.db.execute("DELETE FROM sessions WHERE user_id=?", (key,))
    else:
        key = g.db.execute(
            "INSERT INTO users (username,role,hotel_id,active,password_hash) VALUES (?,?,?,?,?)",
            (*fields, generate_password_hash(password)),
        ).lastrowid
    g.db.execute(
        "UPDATE users SET display_name=? WHERE id=?", (data.get("display_name", "").strip(), key)
    )
    audit(
        g.user["id"],
        hotel,
        "维护账号",
        "账号",
        key,
        account_snapshot(old) if old else None,
        account_snapshot(by_id("users", key)),
        data.get("reason", ""),
    )
    flash("账号资料已保存。")
    return redirect(url_for("manage.accounts"), 303)
