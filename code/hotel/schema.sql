CREATE TABLE IF NOT EXISTS settings (
    name TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS hotels (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    city TEXT NOT NULL,
    zone TEXT NOT NULL,     -- 时区
    active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    UNIQUE (city, name)
);

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('guest', 'staff', 'admin')),
    hotel_id INTEGER REFERENCES hotels,
    active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    CHECK ((role = 'staff') = (hotel_id IS NOT NULL))   -- staff必须有酒店
);

CREATE TABLE IF NOT EXISTS sessions (
    token TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users,
    expires INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS rooms (
    id INTEGER PRIMARY KEY,
    hotel_id INTEGER NOT NULL REFERENCES hotels,
    name TEXT NOT NULL,
    capacity INTEGER NOT NULL CHECK (capacity > 0),
    active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    UNIQUE (hotel_id, name)
);

CREATE TABLE IF NOT EXISTS supply (
    room_id INTEGER NOT NULL REFERENCES rooms,
    day TEXT NOT NULL,
    quantity INTEGER NOT NULL CHECK (quantity >= 0),
    used INTEGER NOT NULL DEFAULT 0 CHECK (used BETWEEN 0 AND quantity),
    price INTEGER NOT NULL CHECK (price >= 0),
    stopped INTEGER NOT NULL DEFAULT 0 CHECK (stopped IN (0, 1)),
    PRIMARY KEY (room_id, day)
);

CREATE TABLE IF NOT EXISTS closures (
    id INTEGER PRIMARY KEY,
    hotel_id INTEGER NOT NULL REFERENCES hotels,
    start TEXT NOT NULL,
    end TEXT NOT NULL CHECK (end > start),
    reason TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY,
    guest_id INTEGER NOT NULL REFERENCES users,
    room_id INTEGER NOT NULL REFERENCES rooms,
    start TEXT NOT NULL,
    end TEXT NOT NULL CHECK (end > start),
    guests INTEGER NOT NULL CHECK (guests > 0),
    state TEXT NOT NULL CHECK (state IN
        ('pending', 'confirmed', 'rejected', 'cancelled', 'in_house', 'finished')),
    total INTEGER NOT NULL CHECK (total >= 0),
    version INTEGER NOT NULL DEFAULT 1,
    request_key TEXT NOT NULL,
    original_payload TEXT NOT NULL,
    created TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    UNIQUE (guest_id, request_key)
);

CREATE UNIQUE INDEX IF NOT EXISTS active_booking
    ON orders (guest_id, room_id, start, end)
    WHERE state IN ('pending', 'confirmed', 'in_house');

CREATE INDEX IF NOT EXISTS orders_room_start ON orders (room_id, start);
CREATE INDEX IF NOT EXISTS orders_guest ON orders (guest_id, id);

CREATE TABLE IF NOT EXISTS nights (
    order_id INTEGER NOT NULL REFERENCES orders,
    day TEXT NOT NULL,
    price INTEGER NOT NULL CHECK (price >= 0),
    PRIMARY KEY (order_id, day)
);

CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY,
    time TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    actor INTEGER NOT NULL REFERENCES users,
    hotel_id INTEGER REFERENCES hotels,
    action TEXT NOT NULL,
    object_type TEXT NOT NULL,
    object_id INTEGER NOT NULL,
    before_value TEXT NOT NULL,
    after_value TEXT NOT NULL,
    reason TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS audit_hotel ON audit (hotel_id, id);

CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit
BEGIN
    SELECT RAISE(ABORT, 'append-only audit');
END;

CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit
BEGIN
    SELECT RAISE(ABORT, 'append-only audit');
END;
