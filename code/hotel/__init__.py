"""Application factory for the local hotel booking system."""

import sqlite3
from pathlib import Path

from flask import Flask, render_template, request

from . import auth, catalog, db, manage, operations, order_views
from .booking import quote_token
from .domain import ROLES, STATES, Problem, money

ROOT = Path(__file__).resolve().parent.parent


def create_app(database=None, **config):
    app = Flask(
        __name__,
        template_folder=str(ROOT / "templates"),
        static_folder=str(ROOT / "static"),
    )
    path = str(database or ROOT / "instance" / "hotel.db")
    app.config.update(
        DATABASE=path,
        SECRET_KEY=db.initialize(path),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
    )
    app.config.update(config)
    for blueprint in (auth.bp, catalog.bp, order_views.bp, operations.bp, manage.bp):
        app.register_blueprint(blueprint)

    @app.before_request
    def prepare():
        if request.endpoint != "static":
            db.open_request()
            auth.load_user()

    app.after_request(db.finish_request)
    app.teardown_request(db.close_request)
    app.jinja_env.globals.update(
        csrf_token=auth.csrf_token, quote_token=quote_token, states=STATES, roles=ROLES
    )
    app.jinja_env.filters["money"] = money

    @app.errorhandler(Problem)
    def expected(error):
        return render_template("error.html", message=str(error), status=error.status), error.status

    @app.errorhandler(sqlite3.IntegrityError)
    def conflict(error):
        app.logger.info("Database constraint: %s", error)
        return (
            render_template(
                "error.html", message="记录存在冲突，请核对名称、账号或库存。", status=409
            ),
            409,
        )

    return app
