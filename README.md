# 🏦 LedgerCore

A **double-entry bookkeeping core** — the accounting model every real
banking system, payment processor, and accounting platform is built on.
Every transaction is a set of entries where total debits equal total
credits, enforced atomically: the books can never be left unbalanced,
not even under a crash mid-write (backed by SQLite's ACID transactions).

> General software-engineering portfolio project (not AI/cybersecurity)
> — built for bank/fintech backend-engineering interviews.

---

## Why double-entry, and why this design

Every real accounting system — from a bank's core ledger to Stripe's
internal balance tracking — uses double-entry bookkeeping because it's
**self-auditing**: if debits ever stop equaling credits across the whole
ledger, you know immediately that something is corrupted, without
needing a separate reconciliation process. This project implements that
invariant as a hard constraint the code cannot violate, not just a
convention application code is expected to follow.

**Design decisions that matter for a banking context:**
- **Idempotency keys** — posting the same transaction twice with the
  same key is a no-op, not a double-charge. This is exactly how real
  payment APIs (Stripe, banking rails) prevent duplicate processing on
  network retries.
- **Atomicity** — a transaction either posts completely or not at all;
  there's no way to observe a half-applied transaction (tested
  explicitly — see `test_unbalanced_transaction_not_partially_applied`).
- **Overdraft control per-account** — accounts default to no overdraft
  (a real constraint for most account types); explicitly flagged
  accounts (e.g. a credit line) can go negative.
- **Trial balance** — the fundamental audit report: total debits must
  equal total credits across the *entire* ledger, always. Exposed as an
  API endpoint you'd wire into a real audit/compliance dashboard.

## Example

```python
from ledger import Ledger, Entry, AccountType

ledger = Ledger("bank.db")  # or ":memory:" for in-memory
alice = ledger.create_account("Alice Checking", AccountType.ASSET)
equity = ledger.create_account("Owner Equity", AccountType.EQUITY)

# fund Alice's account (double-entry: debit asset, credit equity)
ledger.post_transaction([
    Entry(account_id=alice, debit=1000),
    Entry(account_id=equity, credit=1000),
], idempotency_key="initial-deposit-001")

bob = ledger.create_account("Bob Checking", AccountType.ASSET)
ledger.transfer(alice, bob, 200, description="Alice pays Bob")

print(ledger.get_balance(alice))     # 800.0
print(ledger.trial_balance())        # {'total_debits': 1200.0, 'total_credits': 1200.0, 'balanced': True}
```

## Project structure

```
LedgerCore/
├── backend/
│   ├── ledger.py            # core double-entry engine (SQLite-backed)
│   ├── app.py                 # FastAPI service
│   ├── tests/
│   │   └── test_ledger.py       # 11 tests incl. atomicity + idempotency
├── frontend/
│   └── index.html                # account creation + transfer demo
├── requirements.txt
└── README.md
```

## Running it

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

cd backend
python -m pytest tests/ -q   # 11/11 should pass
python app.py                 # FastAPI on http://localhost:8011
```

Open `frontend/index.html` to create accounts and transfer funds, and
watch the trial balance stay at zero net difference after every
transaction.

## What's tested (11 tests)

Zero-balance new accounts, balanced transactions posting correctly,
**unbalanced transactions rejected**, **unbalanced transactions leaving
zero side effects** (true atomicity, not just validation), transfers
between accounts, **overdraft blocked by default**, overdraft allowed
when explicitly flagged, **idempotency key preventing duplicate
posting**, trial balance staying balanced across multiple transactions,
statement ordering, and error handling for nonexistent accounts.

## Honest limitations / what a real banking core adds on top

This is a **single-process, single-database** ledger — real banking
cores add: multi-currency support with FX conversion entries, scheduled/
batch transaction processing, real-time fraud/AML screening hooks
before a transaction posts, distributed consensus for multi-region
consistency, and regulatory reporting pipelines. This project
demonstrates the accounting *invariant* correctly; a production core
banking system is a much larger compliance and distributed-systems
problem built around this same fundamental model.

## What to say about this in an interview

- "I built a double-entry ledger with atomicity and idempotency as
  first-class guarantees, not application-level conventions — the
  database schema and transaction logic make an unbalanced or
  duplicate-posted transaction structurally impossible."
- Be ready to explain why idempotency keys matter for payment systems
  specifically (network retries must never double-charge).
- Be upfront about what's out of scope (multi-currency, distributed
  consensus, compliance pipelines) — shows you understand the
  difference between the accounting model and a production banking core.

## License

MIT — see `LICENSE`.
