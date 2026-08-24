"""
ledger.py -- a double-entry bookkeeping core, the same accounting model
real banking cores (and every accounting system) are built on: every
transaction is a set of entries where total debits == total credits,
enforced atomically. No transaction can ever leave the books unbalanced,
even under concurrent access or a crash mid-write (SQLite's ACID
transaction guarantees back this).

Account types follow standard accounting convention:
  ASSET, EXPENSE       -> debit increases balance, credit decreases
  LIABILITY, EQUITY, REVENUE -> credit increases balance, debit decreases
"""

import sqlite3
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from enum import Enum
from typing import Optional


class AccountType(Enum):
    ASSET = "asset"
    LIABILITY = "liability"
    EQUITY = "equity"
    REVENUE = "revenue"
    EXPENSE = "expense"


DEBIT_INCREASES = {AccountType.ASSET, AccountType.EXPENSE}


@dataclass
class Entry:
    account_id: int
    debit: float = 0.0
    credit: float = 0.0


class LedgerError(Exception):
    pass


class UnbalancedTransactionError(LedgerError):
    pass


class InsufficientFundsError(LedgerError):
    pass


class Ledger:
    def __init__(self, db_path: str = ":memory:"):
        self.conn = sqlite3.connect(db_path)
        self.conn.execute("PRAGMA foreign_keys = ON")
        self._init_schema()

    def _init_schema(self):
        self.conn.executescript("""
            CREATE TABLE IF NOT EXISTS accounts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                type TEXT NOT NULL,
                allow_overdraft INTEGER NOT NULL DEFAULT 0,
                created_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS transactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                idempotency_key TEXT UNIQUE,
                description TEXT,
                created_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS entries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                transaction_id INTEGER NOT NULL REFERENCES transactions(id),
                account_id INTEGER NOT NULL REFERENCES accounts(id),
                debit REAL NOT NULL DEFAULT 0,
                credit REAL NOT NULL DEFAULT 0
            );
            CREATE INDEX IF NOT EXISTS idx_entries_account ON entries(account_id);
        """)
        self.conn.commit()

    @contextmanager
    def _tx(self):
        try:
            yield self.conn
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise

    # ------------------------------------------------------------------
    def create_account(self, name: str, acc_type: AccountType, allow_overdraft: bool = False) -> int:
        with self._tx() as conn:
            cur = conn.execute(
                "INSERT INTO accounts (name, type, allow_overdraft, created_at) VALUES (?, ?, ?, ?)",
                (name, acc_type.value, int(allow_overdraft), time.time()),
            )
            return cur.lastrowid

    def get_account_type(self, account_id: int) -> AccountType:
        row = self.conn.execute("SELECT type FROM accounts WHERE id = ?", (account_id,)).fetchone()
        if row is None:
            raise LedgerError(f"account {account_id} does not exist")
        return AccountType(row[0])

    def post_transaction(self, entries: list[Entry], description: str = "",
                          idempotency_key: Optional[str] = None) -> int:
        """
        Posts a set of entries as a single atomic transaction. Raises
        UnbalancedTransactionError if total debits != total credits.
        Idempotent: calling again with the same idempotency_key returns
        the original transaction id without posting a duplicate.
        """
        if idempotency_key:
            existing = self.conn.execute(
                "SELECT id FROM transactions WHERE idempotency_key = ?", (idempotency_key,)
            ).fetchone()
            if existing:
                return existing[0]

        total_debit = sum(e.debit for e in entries)
        total_credit = sum(e.credit for e in entries)
        if round(total_debit, 6) != round(total_credit, 6):
            raise UnbalancedTransactionError(
                f"total debits ({total_debit}) != total credits ({total_credit})"
            )
        if not entries:
            raise LedgerError("transaction must have at least one entry")

        # overdraft check: for accounts that don't allow it, a debit-decrease
        # account (liability/equity/revenue) can't go negative, nor can an
        # asset/expense account go negative on a credit that exceeds balance
        for e in entries:
            acc_type = self.get_account_type(e.account_id)
            allow_overdraft = self.conn.execute(
                "SELECT allow_overdraft FROM accounts WHERE id = ?", (e.account_id,)
            ).fetchone()[0]
            if allow_overdraft:
                continue
            projected = self.get_balance(e.account_id)
            if acc_type in DEBIT_INCREASES:
                projected += e.debit - e.credit
            else:
                projected += e.credit - e.debit
            if projected < 0:
                raise InsufficientFundsError(
                    f"account {e.account_id} would go negative ({projected}); overdraft not allowed"
                )

        with self._tx() as conn:
            cur = conn.execute(
                "INSERT INTO transactions (idempotency_key, description, created_at) VALUES (?, ?, ?)",
                (idempotency_key, description, time.time()),
            )
            tx_id = cur.lastrowid
            for e in entries:
                conn.execute(
                    "INSERT INTO entries (transaction_id, account_id, debit, credit) VALUES (?, ?, ?, ?)",
                    (tx_id, e.account_id, e.debit, e.credit),
                )
            return tx_id

    def get_balance(self, account_id: int) -> float:
        acc_type = self.get_account_type(account_id)
        row = self.conn.execute(
            "SELECT COALESCE(SUM(debit),0), COALESCE(SUM(credit),0) FROM entries WHERE account_id = ?",
            (account_id,),
        ).fetchone()
        total_debit, total_credit = row
        if acc_type in DEBIT_INCREASES:
            return round(total_debit - total_credit, 6)
        return round(total_credit - total_debit, 6)

    def get_statement(self, account_id: int) -> list[dict]:
        rows = self.conn.execute("""
            SELECT t.id, t.description, t.created_at, e.debit, e.credit
            FROM entries e JOIN transactions t ON e.transaction_id = t.id
            WHERE e.account_id = ?
            ORDER BY t.created_at ASC
        """, (account_id,)).fetchall()
        return [
            {"transaction_id": r[0], "description": r[1], "timestamp": r[2],
             "debit": r[3], "credit": r[4]}
            for r in rows
        ]

    def trial_balance(self) -> dict:
        """Sum of all debits should always equal sum of all credits
        across the entire ledger -- the fundamental audit invariant."""
        row = self.conn.execute(
            "SELECT COALESCE(SUM(debit),0), COALESCE(SUM(credit),0) FROM entries"
        ).fetchone()
        total_debit, total_credit = row
        return {
            "total_debits": round(total_debit, 6),
            "total_credits": round(total_credit, 6),
            "balanced": round(total_debit, 6) == round(total_credit, 6),
        }

    def transfer(self, from_account: int, to_account: int, amount: float,
                 description: str = "", idempotency_key: Optional[str] = None) -> int:
        """Convenience helper for the common case: moving money between
        two asset accounts (e.g. two customer accounts)."""
        return self.post_transaction(
            [Entry(account_id=from_account, credit=amount),
             Entry(account_id=to_account, debit=amount)],
            description=description, idempotency_key=idempotency_key,
        )
