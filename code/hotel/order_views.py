"""Pages for booking, reviewing and acting on scoped orders."""

import secrets

from flask import Blueprint, g, redirect, render_template, request, url_for

from . import booking
from .auth import allow
from .catalog import ROOMS, quote
from .db import rows
from .domain import STATES, Problem, iso_day, today

bp = Blueprint("orders", __name__)


@bp.get("/reserve")
@allow("guest")
def reserve():
    """
    GET，预订确认页。重新核价，并生成一次性的 request_key
    """
    room, period, guests = booking.selection(request.args)
    prices = quote(room, period, guests)
    return render_template(
        "reserve.html",
        room=room,
        period=period,
        guests=guests,
        prices=prices,
        request_key=secrets.token_urlsafe(20),
    )


@bp.post("/orders")
@allow("guest")
def create():
    """
    POST，调 booking.create，成功后 303 跳到订单详情。
    """
    order_id = booking.create(request.form)
    return redirect(url_for("orders.detail", order_id=order_id), 303)


def order_page(selected=None):
    guest = g.user["role"] == "guest"
    where = "o.guest_id=?" if guest else "r.hotel_id=?"
    params = [g.user["id"] if guest else g.user["hotel_id"]]
    state = request.args.get("state", "")
    if state:
        if state not in STATES:
            raise Problem("未知订单状态。")
        where += " AND o.state=?"
        params.append(state)
    if not guest:
        query = request.args.get("q", "").strip().lstrip("#")
        if query:
            where += " AND (instr(u.username,?) OR instr(CAST(o.id AS TEXT),?))"
            params.extend((query, query))
        for key, op in (("start", ">="), ("end", "<=")):
            if request.args.get(key):
                where += f" AND o.start{op}?"
                params.append(iso_day(request.args[key]).isoformat())
    orders = rows(booking.ORDER_VIEW + " WHERE " + where + " ORDER BY o.id DESC", params)
    if not guest and request.args.get("affected") == "1":
        orders = [
            order
            for order in orders
            if order["state"] in {"pending", "confirmed", "in_house"} and booking.impacted(order)
        ]
    order = selected if selected is not None else next(iter(orders), None)
    context = order_context(order) if order else {}
    filters = {
        key: request.args[key]
        for key in ("q", "state", "start", "end", "affected")
        if request.args.get(key)
    }
    return render_template("orders.html", orders=orders, guest=guest, filters=filters, **context)


@bp.get("/orders")
@allow("guest", "staff")
def index():
    return order_page()


@bp.get("/orders/<int:order_id>")
@allow("guest", "staff")
def detail(order_id):
    return order_page(booking.permitted_order(order_id))


def order_context(order):
    affected = booking.impacted(order)
    guest = g.user["role"] == "guest"
    local_day = today(order["zone"]).isoformat()
    actions = []
    for action, (allowed, _) in booking.TRANSITIONS.items():
        if order["state"] not in allowed or guest != (action == "cancel"):
            continue
        if action == "disrupt" and not affected:
            continue
        if affected and action in {"checkin", "confirm", "reject"}:
            continue
        if action == "checkin" and not order["start"] <= local_day < order["end"]:
            continue
        actions.append(action)
    editable = guest and order["state"] in {"pending", "confirmed"} and local_day < order["start"]
    return dict(
        order=order,
        nights=booking.order_nights(order["id"]),
        affected=affected,
        actions=actions,
        editable=editable,
        labels=booking.ACTIONS,
    )


@bp.get("/orders/<int:order_id>/change")
@allow("guest")
def change(order_id):
    """
    GET，改单表单页，选新房型、日期、人数
    """
    order = booking.permitted_order(order_id)
    if not order_context(order)["editable"]:
        raise Problem("此订单当前不能修改。", 409)
    rooms = rows(ROOMS + " WHERE r.active AND h.active ORDER BY h.name,r.name")
    return render_template("change.html", order=order, rooms=rooms)


@bp.get("/orders/<int:order_id>/quote")
@allow("guest")
def preview_edit(order_id):
    """
    GET，新旧报价对比和价差页
    """
    order = booking.permitted_order(order_id)
    room, period, guests, prices = booking.edit_quote(order, request.args)
    return render_template(
        "edit_quote.html",
        order=order,
        old_prices=booking.order_nights(order_id),
        room=room,
        period=period,
        guests=guests,
        prices=prices,
        total=sum(prices.values()),
    )


@bp.post("/orders/<int:order_id>/edit")
@allow("guest")
def edit(order_id):
    """
    POST，提交改单
    """
    booking.edit(booking.permitted_order(order_id), request.form)
    return redirect(url_for("orders.detail", order_id=order_id), 303)


@bp.post("/orders/<int:order_id>/actions/<action>")
@allow("guest", "staff")
def act(order_id, action):
    booking.transition(booking.permitted_order(order_id), action, request.form)
    return redirect(url_for("orders.detail", order_id=order_id), 303)
