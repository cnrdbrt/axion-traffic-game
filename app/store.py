from __future__ import annotations

import json
import os
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator


class Store:
    def __init__(self, path: str):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        with self.lock:
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.execute("PRAGMA foreign_keys=ON")
            self.db.executescript("""
            CREATE TABLE IF NOT EXISTS players (
                id TEXT PRIMARY KEY, label TEXT NOT NULL, currency TEXT NOT NULL,
                balance INTEGER NOT NULL CHECK(balance >= 0), created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS wallet_transactions (
                id TEXT PRIMARY KEY, player_id TEXT NOT NULL REFERENCES players(id),
                kind TEXT NOT NULL CHECK(kind IN ('debit','credit','refund')),
                amount INTEGER NOT NULL CHECK(amount > 0), created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS cameras (
                id TEXT PRIMARY KEY, name TEXT NOT NULL, url TEXT NOT NULL UNIQUE,
                url_type TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1,
                line_json TEXT NOT NULL, last_error TEXT NOT NULL DEFAULT '',
                attribution TEXT NOT NULL DEFAULT '', source TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS rounds (
                id TEXT PRIMARY KEY, camera_id TEXT NOT NULL REFERENCES cameras(id),
                state TEXT NOT NULL, threshold REAL NOT NULL, betting_seconds INTEGER NOT NULL,
                duration_seconds INTEGER NOT NULL, odds_over REAL NOT NULL, odds_under REAL NOT NULL,
                betting_opened_at TEXT NOT NULL, betting_closes_at TEXT NOT NULL,
                started_at TEXT, ends_at TEXT, settled_at TEXT, count INTEGER NOT NULL DEFAULT 0,
                feed_healthy INTEGER NOT NULL DEFAULT 0, void_reason TEXT NOT NULL DEFAULT '',
                result TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS rounds_state_idx ON rounds(state, created_at);
            CREATE TABLE IF NOT EXISTS bets (
                id TEXT PRIMARY KEY, round_id TEXT NOT NULL REFERENCES rounds(id),
                player_id TEXT NOT NULL REFERENCES players(id), side TEXT NOT NULL CHECK(side IN ('over','under')),
                stake INTEGER NOT NULL CHECK(stake > 0), odds REAL NOT NULL,
                state TEXT NOT NULL CHECK(state IN ('accepted','won','lost','refunded')),
                payout INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS bets_round_idx ON bets(round_id, created_at);
            CREATE TABLE IF NOT EXISTS crossing_events (
                id TEXT PRIMARY KEY, round_id TEXT NOT NULL REFERENCES rounds(id),
                track_id INTEGER NOT NULL, crossed_at TEXT NOT NULL, direction TEXT NOT NULL,
                evidence_hash TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS audit_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL,
                actor TEXT NOT NULL, action TEXT NOT NULL, entity_id TEXT NOT NULL,
                data_json TEXT NOT NULL
            );
            """)
            # Upgrade databases created by earlier prototype commits.
            camera_columns = {row[1] for row in self.db.execute("PRAGMA table_info(cameras)").fetchall()}
            if "attribution" not in camera_columns:
                self.db.execute("ALTER TABLE cameras ADD COLUMN attribution TEXT NOT NULL DEFAULT ''")
            if "source" not in camera_columns:
                self.db.execute("ALTER TABLE cameras ADD COLUMN source TEXT NOT NULL DEFAULT ''")
        self.ensure_player(
            os.getenv("AXION_TRAFFIC_DEMO_PLAYER", "demo-player"),
            "Demo Player",
            os.getenv("AXION_TRAFFIC_CURRENCY", "EUR"),
            int(os.getenv("AXION_TRAFFIC_STARTING_BALANCE", "100000")),
        )

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self.lock:
            self.db.execute("BEGIN IMMEDIATE")
            try:
                yield self.db
            except Exception:
                self.db.rollback()
                raise
            else:
                self.db.commit()

    def ensure_player(self, player_id: str, label: str, currency: str, balance: int) -> None:
        with self.transaction() as db:
            db.execute(
                "INSERT OR IGNORE INTO players(id,label,currency,balance,created_at) VALUES(?,?,?,?,datetime('now'))",
                (player_id, label, currency, balance),
            )

    def player(self, player_id: str = "demo-player") -> dict[str, Any]:
        with self.lock:
            row = self.db.execute("SELECT * FROM players WHERE id=?", (player_id,)).fetchone()
        if row is None:
            raise KeyError("player not found")
        return dict(row)

    def list_cameras(self) -> list[dict[str, Any]]:
        with self.lock:
            rows = self.db.execute("SELECT * FROM cameras ORDER BY created_at DESC").fetchall()
        out = []
        for row in rows:
            item = dict(row)
            item["line"] = json.loads(item.pop("line_json"))
            item["enabled"] = bool(item["enabled"])
            out.append(item)
        return out

    def camera(self, camera_id: str) -> dict[str, Any] | None:
        with self.lock:
            row = self.db.execute("SELECT * FROM cameras WHERE id=?", (camera_id,)).fetchone()
        if row is None:
            return None
        item = dict(row)
        item["line"] = json.loads(item.pop("line_json"))
        item["enabled"] = bool(item["enabled"])
        return item

    def add_camera(self, item: dict[str, Any]) -> dict[str, Any]:
        with self.transaction() as db:
            db.execute(
                """INSERT INTO cameras(id,name,url,url_type,enabled,line_json,created_at,attribution,source)
                   VALUES(?,?,?,?,?,?,?,?,?)""",
                (item["id"], item["name"], item["url"], item["url_type"],
                 int(item.get("enabled", True)), json.dumps(item["line"]), item["created_at"],
                 item.get("attribution", ""), item.get("source", "")),
            )
        return self.camera(item["id"]) or item

    def update_camera(self, camera_id: str, values: dict[str, Any]) -> dict[str, Any] | None:
        current = self.camera(camera_id)
        if current is None:
            return None
        current.update(values)
        with self.transaction() as db:
            db.execute(
                "UPDATE cameras SET name=?,url=?,url_type=?,enabled=?,line_json=?,last_error=?,attribution=?,source=? WHERE id=?",
                (current["name"], current["url"], current["url_type"], int(current["enabled"]),
                 json.dumps(current["line"]), current.get("last_error", ""),
                 current.get("attribution", ""), current.get("source", ""), camera_id),
            )
        return self.camera(camera_id)

    def current_round(self) -> dict[str, Any] | None:
        with self.lock:
            row = self.db.execute(
                "SELECT * FROM rounds WHERE state IN ('betting_open','live','settling') ORDER BY created_at DESC LIMIT 1"
            ).fetchone()
        return dict(row) if row else None

    def round(self, round_id: str) -> dict[str, Any] | None:
        with self.lock:
            row = self.db.execute("SELECT * FROM rounds WHERE id=?", (round_id,)).fetchone()
            bets = self.db.execute(
                "SELECT b.*,p.label,p.currency FROM bets b JOIN players p ON p.id=b.player_id WHERE b.round_id=? ORDER BY b.created_at",
                (round_id,),
            ).fetchall()
        if not row:
            return None
        result = dict(row)
        result["bets"] = [dict(x) for x in bets]
        return result

    def list_rounds(self, limit: int = 30) -> list[dict[str, Any]]:
        with self.lock:
            rows = self.db.execute("SELECT * FROM rounds ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
        return [dict(row) for row in rows]

    def bets_for_round(self, round_id: str) -> list[dict[str, Any]]:
        with self.lock:
            rows = self.db.execute(
                "SELECT b.*,p.label,p.currency FROM bets b JOIN players p ON p.id=b.player_id WHERE b.round_id=? ORDER BY b.created_at",
                (round_id,),
            ).fetchall()
        return [dict(x) for x in rows]

    def audit(self, actor: str, action: str, entity_id: str, data: dict[str, Any]) -> None:
        with self.transaction() as db:
            db.execute(
                "INSERT INTO audit_events(at,actor,action,entity_id,data_json) VALUES(datetime('now'),?,?,?,?)",
                (actor, action, entity_id, json.dumps(data, separators=(",", ":"))),
            )

    def close(self) -> None:
        with self.lock:
            self.db.close()
