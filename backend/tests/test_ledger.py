import os
import sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from ledger import Ledger, Entry, AccountType, UnbalancedTransactionError, InsufficientFundsError


@pytest.fixture
def ledger():
    return Ledger(":memory:")


def test_create_account_and_zero_balance(ledger):
    acc = ledger.create_account("Alice Checking", AccountType.ASSET, allow_overdraft=True)
    assert ledger.get_balance(acc) == 0.0


def test_balanced_transaction_posts_successfully(ledger):
    cash = ledger.create_account("Cash", AccountType.ASSET, allow_overdraft=True)
    revenue = ledger.create_account("Revenue", AccountType.REVENUE)
    ledger.post_transaction([
        Entry(account_id=cash, debit=100),
        Entry(account_id=revenue, credit=100),
    ], description="Sale")
    assert ledger.get_balance(cash) == 100
    assert ledger.get_balance(revenue) == 100


def test_unbalanced_transaction_rejected(ledger):
    cash = ledger.create_account("Cash", AccountType.ASSET, allow_overdraft=True)
    revenue = ledger.create_account("Revenue", AccountType.REVENUE)
    with pytest.raises(UnbalancedTransactionError):
        ledger.post_transaction([
            Entry(account_id=cash, debit=100),
            Entry(account_id=revenue, credit=90),
        ])


def test_unbalanced_transaction_not_partially_applied(ledger):
    cash = ledger.create_account("Cash", AccountType.ASSET, allow_overdraft=True)
    revenue = ledger.create_account("Revenue", AccountType.REVENUE)
    try:
        ledger.post_transaction([
            Entry(account_id=cash, debit=100),
            Entry(account_id=revenue, credit=90),
        ])
    except UnbalancedTransactionError:
        pass
    # neither account should have moved at all
    assert ledger.get_balance(cash) == 0
    assert ledger.get_balance(revenue) == 0


def test_transfer_between_two_accounts():
    ledger = Ledger(":memory:")
    alice = ledger.create_account("Alice", AccountType.ASSET)
    bob = ledger.create_account("Bob", AccountType.ASSET)
    equity = ledger.create_account("Owner Equity", AccountType.EQUITY)
    ledger.post_transaction([Entry(account_id=alice, debit=500), Entry(account_id=equity, credit=500)])
    ledger.transfer(alice, bob, 200, description="Alice pays Bob")
    assert ledger.get_balance(alice) == 300
    assert ledger.get_balance(bob) == 200


def test_overdraft_blocked_by_default(ledger):
    alice = ledger.create_account("Alice", AccountType.ASSET)  # overdraft NOT allowed
    bob = ledger.create_account("Bob", AccountType.ASSET, allow_overdraft=True)
    with pytest.raises(InsufficientFundsError):
        ledger.transfer(alice, bob, 100, description="should fail, alice has 0")


def test_overdraft_allowed_when_flagged(ledger):
    alice = ledger.create_account("Alice", AccountType.ASSET, allow_overdraft=True)
    bob = ledger.create_account("Bob", AccountType.ASSET, allow_overdraft=True)
    ledger.transfer(alice, bob, 100, description="overdraft ok")
    assert ledger.get_balance(alice) == -100
    assert ledger.get_balance(bob) == 100


def test_idempotency_key_prevents_double_posting(ledger):
    alice = ledger.create_account("Alice", AccountType.ASSET, allow_overdraft=True)
    equity = ledger.create_account("Equity", AccountType.EQUITY)
    key = "deposit-req-12345"
    tx1 = ledger.post_transaction(
        [Entry(account_id=alice, debit=100), Entry(account_id=equity, credit=100)],
        idempotency_key=key,
    )
    tx2 = ledger.post_transaction(
        [Entry(account_id=alice, debit=100), Entry(account_id=equity, credit=100)],
        idempotency_key=key,
    )
    assert tx1 == tx2
    assert ledger.get_balance(alice) == 100  # not 200 -- second call was a no-op


def test_trial_balance_always_balanced(ledger):
    cash = ledger.create_account("Cash", AccountType.ASSET, allow_overdraft=True)
    revenue = ledger.create_account("Revenue", AccountType.REVENUE)
    expense = ledger.create_account("Expense", AccountType.EXPENSE, allow_overdraft=True)
    ledger.post_transaction([Entry(account_id=cash, debit=1000), Entry(account_id=revenue, credit=1000)])
    ledger.post_transaction([Entry(account_id=expense, debit=300), Entry(account_id=cash, credit=300)])
    tb = ledger.trial_balance()
    assert tb["balanced"] is True
    assert tb["total_debits"] == tb["total_credits"]


def test_statement_returns_entries_in_order(ledger):
    cash = ledger.create_account("Cash", AccountType.ASSET, allow_overdraft=True)
    revenue = ledger.create_account("Revenue", AccountType.REVENUE)
    ledger.post_transaction([Entry(account_id=cash, debit=50), Entry(account_id=revenue, credit=50)], description="first")
    ledger.post_transaction([Entry(account_id=cash, debit=25), Entry(account_id=revenue, credit=25)], description="second")
    stmt = ledger.get_statement(cash)
    assert len(stmt) == 2
    assert stmt[0]["description"] == "first"
    assert stmt[1]["description"] == "second"


def test_nonexistent_account_raises(ledger):
    with pytest.raises(Exception):
        ledger.get_balance(9999)
