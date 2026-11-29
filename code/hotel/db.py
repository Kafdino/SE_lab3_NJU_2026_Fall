"""SQLite connection and request transaction boundaries."""

import json
import secrets
import sqlite3
from pathlib import Path

from flask import current_app, g, request


def connect(path):
    """Use explicit transactions so inventory and audit share one commit."""
    db = sqlite3.connect(path, isolation_level=None, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


def initialize(path):
    """Create missing tables and read the persistent cookie signing key."""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    db = connect(path)
    try:
        db.execute("PRAGMA journal_mode = WAL")
        db.executescript(Path(__file__).with_name("schema.sql").read_text("utf-8"))
        db.execute("BEGIN IMMEDIATE")
        for table, column in (
            ("hotels", "address"),
            ("rooms", "description"),
            ("rooms", "bed"),
            ("users", "display_name"),
        ):
            fields = {row["name"] for row in db.execute(f"PRAGMA table_info({table})")}
            if column not in fields:
                db.execute(f"ALTER TABLE {table} ADD COLUMN {column} TEXT NOT NULL DEFAULT ''")
        db.execute(
            "INSERT OR IGNORE INTO settings VALUES ('secret', ?)",
            (secrets.token_hex(32),),
        )
        db.commit()
        return db.execute("SELECT value FROM settings WHERE name='secret'").fetchone()[0]
    finally:
        db.close()


def open_request():
    """
    POST 用 BEGIN IMMEDIATE，请求一开始就拿到 SQLite 写锁，所有写请求排队，因此"读库存 → 判断 → 扣库存"之间不会被别人插进来；
    GET 用普通 BEGIN，只读
    防超卖的主要机制。
    """
    g.db = connect(current_app.config["DATABASE"])
    # All writers reserve the same SQLite write lock before reading stock.
    g.db.execute("BEGIN IMMEDIATE" if request.method == "POST" else "BEGIN")


def finish_request(response):
    db = g.get("db")
    if db is not None:
        if response.status_code < 400:
            db.commit()
        else:
            db.rollback()
    return response


def close_request(_error):
    if db := g.pop("db", None):
        db.close()


def rows(sql, params=()):
    return g.db.execute(sql, params).fetchall()


def one(sql, params=()):
    return g.db.execute(sql, params).fetchone()


def audit(actor, hotel, action, kind, key, before=None, after=None, reason=""):
    """Keep small, structured snapshots alongside the operation that caused them."""

    def encode(value):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)

    g.db.execute(
        """INSERT INTO audit
           (actor, hotel_id, action, object_type, object_id,
            before_value, after_value, reason) VALUES (?,?,?,?,?,?,?,?)""",
        (actor, hotel, action, kind, key, encode(before), encode(after), reason),
    )
