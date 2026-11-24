"""HTTP test clients use isolated copies of the same small demo database."""

import shutil
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from hotel import create_app
from hotel.db import connect, initialize
from hotel.demo import seed_demo


@pytest.fixture(scope="session")
def reference(tmp_path_factory):
    path = tmp_path_factory.mktemp("reference") / "base.db"
    initialize(path)
    seed_demo(path)
    return path


@pytest.fixture
def app(tmp_path, reference):
    path = tmp_path / "hotel.db"
    shutil.copyfile(reference, path)
    return create_app(path, TESTING=True)


@pytest.fixture
def db(app):
    connection = connect(app.config["DATABASE"])
    yield connection
    connection.close()


@pytest.fixture
def stay():
    start = datetime.now(ZoneInfo("Asia/Shanghai")).date() + timedelta(days=3)
    return {
        "room_id": 1,
        "guests": 2,
        "start": start.isoformat(),
        "end": (start + timedelta(days=2)).isoformat(),
        "request_key": "first",
    }


def post(client, path, **data):
    # A login rotates the session, just as it does in the browser.
    with client.session_transaction() as cookie:
        token = cookie.get("csrf")
    if not token:
        client.get("/login")
        with client.session_transaction() as cookie:
            token = cookie["csrf"]
    return client.post(path, data={**data, "csrf": token})


@pytest.fixture
def login(app):
    def build(name):
        client = app.test_client()
        response = post(client, "/login", username=name, password="HotelDemo123")
        assert response.status_code == 303
        return client

    return build
