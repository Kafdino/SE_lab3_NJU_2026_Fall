"""Explicit, single-transaction demo fixture for an empty local installation."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from werkzeug.security import generate_password_hash

from .db import connect

HOTELS = [
    ("云水行馆", "杭州", [("江景大床房", 2, 480), ("庭院双床房", 2, 360), ("家庭套房", 4, 680)]),
    ("秦淮客舍", "南京", [("河畔双床房", 2, 320), ("阁楼大床房", 2, 420)]),
]
DEMO_USERS = [
    ("guest", "guest", None),
    ("guest2", "guest", None),
    ("staff", "staff", 1),
    ("staff2", "staff", 2),
    ("admin", "admin", None),
]


def seed_demo(path):
    """A second invocation leaves all existing users and reservations intact.重复启动不覆盖数据"""
    db = connect(path)
    try:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT 1 FROM users LIMIT 1").fetchone():
            return False
        start = datetime.now(ZoneInfo("Asia/Shanghai")).date()
        for name, city, rooms in HOTELS:
            hotel = db.execute(
                "INSERT INTO hotels (name,city,zone) VALUES (?,?,'Asia/Shanghai')", (name, city)
            ).lastrowid
            for room_name, capacity, price in rooms:
                room = db.execute(
                    "INSERT INTO rooms (hotel_id,name,capacity) VALUES (?,?,?)",
                    (hotel, room_name, capacity),
                ).lastrowid
                for offset in range(90):
                    day = start + timedelta(days=offset)
                    nightly = (price + (60 if day.weekday() >= 5 else 0)) * 100
                    db.execute(
                        "INSERT INTO supply (room_id,day,quantity,price) VALUES (?,?,?,?)",
                        (room, day.isoformat(), 5, nightly),
                    )
        for username, role, hotel_id in DEMO_USERS:
            db.execute(
                "INSERT INTO users (username,password_hash,role,hotel_id) VALUES (?,?,?,?)",
                (username, generate_password_hash("HotelDemo123"), role, hotel_id),
            )
        db.commit()
        return True
    finally:
        db.close()
