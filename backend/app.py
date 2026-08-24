"""
app.py -- FastAPI service for LedgerCore. Single shared in-memory
ledger for the demo (swap the db_path for a file to persist across
restarts, e.g. Ledger("ledger.db")).
"""

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from ledger import Ledger, Entry, AccountType, UnbalancedTransactionError, InsufficientFundsError, LedgerError

app = FastAPI(title="LedgerCore", version="1.0.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

ledger = Ledger(":memory:")


class AccountRequest(BaseModel):
    name: str
    type: str
    allow_overdraft: bool = False


class EntryRequest(BaseModel):
    account_id: int
    debit: float = 0.0
    credit: float = 0.0


class TransactionRequest(BaseModel):
    entries: list[EntryRequest]
    description: str = ""
    idempotency_key: str | None = None


class TransferRequest(BaseModel):
    from_account: int
    to_account: int
    amount: float
    description: str = ""
    idempotency_key: str | None = None


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/accounts")
def create_account(req: AccountRequest):
    try:
        acc_type = AccountType(req.type.lower())
    except ValueError:
        raise HTTPException(400, "invalid account type")
    acc_id = ledger.create_account(req.name, acc_type, req.allow_overdraft)
    return {"account_id": acc_id, "balance": ledger.get_balance(acc_id)}


@app.get("/accounts/{account_id}/balance")
def get_balance(account_id: int):
    try:
        return {"account_id": account_id, "balance": ledger.get_balance(account_id)}
    except LedgerError as e:
        raise HTTPException(404, str(e))


@app.get("/accounts/{account_id}/statement")
def get_statement(account_id: int):
    return ledger.get_statement(account_id)


@app.post("/transactions")
def post_transaction(req: TransactionRequest):
    entries = [Entry(account_id=e.account_id, debit=e.debit, credit=e.credit) for e in req.entries]
    try:
        tx_id = ledger.post_transaction(entries, req.description, req.idempotency_key)
    except UnbalancedTransactionError as e:
        raise HTTPException(400, str(e))
    except InsufficientFundsError as e:
        raise HTTPException(402, str(e))
    except LedgerError as e:
        raise HTTPException(400, str(e))
    return {"transaction_id": tx_id}


@app.post("/transfer")
def transfer(req: TransferRequest):
    try:
        tx_id = ledger.transfer(req.from_account, req.to_account, req.amount,
                                 req.description, req.idempotency_key)
    except InsufficientFundsError as e:
        raise HTTPException(402, str(e))
    except LedgerError as e:
        raise HTTPException(400, str(e))
    return {"transaction_id": tx_id}


@app.get("/trial-balance")
def trial_balance():
    return ledger.trial_balance()


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app:app", host="0.0.0.0", port=8011, reload=True)
