"""Authentication, session revocation and per-request role checks."""

import secrets
import time
from functools import wraps

from flask import Blueprint, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash

from .db import one
from .domain import Problem

bp = Blueprint("auth", __name__)
HOME = {"guest": "public.search", "staff": "orders.index", "admin": "manage.hotels"}


def load_user():
    """
    用 cookie 里的 token 去 sessions 表联表查用户，要求未过期且账号 active=1，结果放进 g.user
    """
    g.user = one(
        """SELECT u.id, u.username, u.display_name, u.role, u.hotel_id, h.name AS hotel, h.city, h.zone
           FROM users u JOIN sessions s ON u.id=s.user_id LEFT JOIN hotels h ON h.id=u.hotel_id
           WHERE s.token=? AND s.expires>? AND u.active=1""",
        (session.get("token"), int(time.time())),
    )
    if request.method == "POST":
        expected = session.get("csrf", "")
        supplied = request.form.get("csrf", "")
        if not expected or not secrets.compare_digest(expected.encode(), supplied.encode()):
            raise Problem("表单已过期，请返回页面后重试。", 403)


def csrf_token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(24)
    return session["csrf"]


def allow(*roles):
    def decorate(view):
        @wraps(view)
        def checked(*args, **kwargs):
            if not g.user:
                raise Problem("请先登录。", 401)
            if g.user["role"] not in roles:
                raise Problem("当前角色没有此操作权限。", 403)
            return view(*args, **kwargs)

        return checked

    return decorate


def revoke():
    """
    删掉数据库里的会话并清空 cookie session
    """
    g.db.execute("DELETE FROM sessions WHERE token=?", (session.get("token"),))
    session.clear()


@bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "GET":
        return render_template("login.html")
    user = one(
        "SELECT * FROM users WHERE username=? AND active=1",
        (request.form.get("username", "").strip(),),
    )
    if not user or not check_password_hash(user["password_hash"], request.form.get("password", "")):
        return render_template("login.html", message="账号或密码有误，或该账号已停用。"), 401
    revoke()
    now = int(time.time())
    g.db.execute("DELETE FROM sessions WHERE expires<=?", (now,))
    token = secrets.token_urlsafe(32)
    g.db.execute("INSERT INTO sessions VALUES (?,?,?)", (token, user["id"], now + 8 * 3600))
    session["token"] = token
    selection = {key: request.args.get(key) for key in ("room_id", "start", "end", "guests")}
    if user["role"] == "guest" and all(selection.values()):
        return redirect(url_for("orders.reserve", **selection), 303)
    if user["role"] == "guest" and request.args.get("destination") == "orders":
        return redirect(url_for("orders.index"), 303)
    return redirect(url_for(HOME[user["role"]]), 303)


@bp.post("/logout")
def logout():
    revoke()
    return redirect(url_for("public.search"), 303)
