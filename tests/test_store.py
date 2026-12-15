import sqlite3

from app.store import Store
from app.wallet import DemoWallet


def camera():
    return {
        "id": "camera-1",
        "name": "Test road feed",
        "url": "https://example.com/stream.m3u8",
        "url_type": "hls",
        "enabled": False,
        "line": {"x1": 0.1, "y1": 0.6, "x2": 0.9, "y2": 0.6},
        "attribution": "Example public feed",
        "source": "Example provider",
        "created_at": "2026-01-01T00:00:00+00:00",
    }


def test_camera_metadata_and_line_roundtrip():
    store = Store(":memory:")
    try:
        inserted = store.add_camera(camera())
        assert inserted["attribution"] == "Example public feed"
        assert inserted["source"] == "Example provider"
        assert inserted["line"]["y1"] == 0.6
        updated = store.update_camera(
            "camera-1",
            {"enabled": True, "line": {"x1": 0.2, "y1": 0.4, "x2": 0.8, "y2": 0.4}},
        )
        assert updated["enabled"] is True
        assert updated["line"]["x1"] == 0.2
        assert updated["attribution"] == "Example public feed"
    finally:
        store.close()


def test_existing_camera_schema_is_upgraded(tmp_path):
    path = tmp_path / "old.db"
    db = sqlite3.connect(path)
    db.execute(
        """CREATE TABLE cameras (
            id TEXT PRIMARY KEY, name TEXT NOT NULL, url TEXT NOT NULL UNIQUE,
            url_type TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1,
            line_json TEXT NOT NULL, last_error TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        )"""
    )
    db.commit()
    db.close()

    store = Store(str(path))
    try:
        columns = {row[1] for row in store.db.execute("PRAGMA table_info(cameras)")}
        assert {"attribution", "source"}.issubset(columns)
    finally:
        store.close()


def test_demo_wallet_debit_and_credit_are_idempotent():
    store = Store(":memory:")
    wallet = DemoWallet(store)
    try:
        before = store.player()["balance"]
        balance_after_debit = wallet.debit("demo-player", 500, "debit-1", "2026-01-01T00:00:00Z")
        assert balance_after_debit == before - 500
        assert wallet.debit("demo-player", 500, "debit-1", "2026-01-01T00:00:00Z") == before - 500
        balance_after_credit = wallet.credit("demo-player", 900, "credit-1", "credit", "2026-01-01T00:00:01Z")
        assert balance_after_credit == before + 400
        assert wallet.credit("demo-player", 900, "credit-1", "credit", "2026-01-01T00:00:01Z") == before + 400
    finally:
        store.close()
