from __future__ import annotations

import sqlite3
from typing import Any

from .store import Store


class InsufficientFunds(Exception):
    pass


class DemoWallet:
    """Idempotent local wallet used only for development and demonstrations."""

    def __init__(self, store: Store):
        self.store = store

    def debit(self, player_id: str, amount: int, transaction_id: str, at: str) -> int:
        with self.store.transaction() as db:
            prior = db.execute("SELECT * FROM wallet_transactions WHERE id=?", (transaction_id,)).fetchone()
            if prior:
                if prior["player_id"] != player_id or prior["kind"] != "debit" or prior["amount"] != amount:
                    raise ValueError("idempotency key reused with different debit")
                row = db.execute("SELECT balance FROM players WHERE id=?", (player_id,)).fetchone()
                return int(row["balance"])
            player = db.execute("SELECT balance FROM players WHERE id=?", (player_id,)).fetchone()
            if not player:
                raise KeyError("player not found")
            if int(player["balance"]) < amount:
                raise InsufficientFunds("insufficient funds")
            db.execute("UPDATE players SET balance=balance-? WHERE id=?", (amount, player_id))
            db.execute(
                "INSERT INTO wallet_transactions(id,player_id,kind,amount,created_at) VALUES(?,?,?,?,?)",
                (transaction_id, player_id, "debit", amount, at),
            )
            return int(player["balance"]) - amount

    def credit(self, player_id: str, amount: int, transaction_id: str, kind: str, at: str) -> int:
        if kind not in {"credit", "refund"} or amount <= 0:
            raise ValueError("invalid credit")
        with self.store.transaction() as db:
            prior = db.execute("SELECT * FROM wallet_transactions WHERE id=?", (transaction_id,)).fetchone()
            if prior:
                if prior["player_id"] != player_id or prior["kind"] != kind or prior["amount"] != amount:
                    raise ValueError("idempotency key reused with different credit")
                row = db.execute("SELECT balance FROM players WHERE id=?", (player_id,)).fetchone()
                return int(row["balance"])
            db.execute("UPDATE players SET balance=balance+? WHERE id=?", (amount, player_id))
            db.execute(
                "INSERT INTO wallet_transactions(id,player_id,kind,amount,created_at) VALUES(?,?,?,?,?)",
                (transaction_id, player_id, kind, amount, at),
            )
            row = db.execute("SELECT balance FROM players WHERE id=?", (player_id,)).fetchone()
            return int(row["balance"])
