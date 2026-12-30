import calendar
import csv
import datetime as dt
import io
import logging
import os
import secrets
import time
import uuid
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, Literal

from fastapi.exceptions import RequestValidationError
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, StringConstraints, model_validator
from sqlalchemy import delete, func, select, inspect, text
from sqlalchemy.orm import Session

from .database import Base, LoginSession, Transaction, User, engine, Budget, get_db
from .security import hash_password, hash_token, verify_password

from .rates import get_rate

from .helpers.limiter import try_attempt, clear_failures
from .helpers.convert import convert

ORIGINS = os.getenv("FRONTEND_ORIGINS", "http://localhost:5500").split(",")
COOKIE_SECURE = os.getenv("COOKIE_SECURE", "true") == "true"
TTL = 8 * 60 * 60
CATEGORIES = {
    "out": {"Food & Snacks", "Transport", "Bills", "Selfcare", "Family",
            "Money Transfer", "Other"},
    "in": {"Salary", "Freelance", "Investments", "Refund", "Gift", "Other"},
}
Month = Annotated[str, Query(pattern=r"^[1-9]\d{3}-(0[1-9]|1[0-2])$")]
DUMMY_HASH = hash_password(secrets.token_hex())


def setup():
    Base.metadata.create_all(engine)
    identity = os.environ["ADMIN_IDENTITY"].strip()
    password = os.environ["ADMIN_PASSWORD"]
    columns = [c["name"] for c in inspect(engine).get_columns("users")]
    if "currency" not in columns:
        with engine.begin() as connection:
            connection.execute(text("ALTER TABLE users ADD COLUMN currency VARCHAR NOT NULL DEFAULT 'INR'"))
    with Session(engine) as db:
        user = db.scalar(select(User).where(User.identity == identity))
        if not user:
            db.add(User(identity=identity, password_hash=hash_password(password)))
        elif not verify_password(password, user.password_hash):
            user.password_hash = hash_password(password)
            db.execute(delete(LoginSession).where(LoginSession.user_id == user.id))
        db.commit()


setup()
app = FastAPI()

@app.exception_handler(RequestValidationError)          
def invalid_input(request: Request, error: RequestValidationError):
    return JSONResponse({"detail": "Please check the fields."}, status_code=422)

@app.middleware("http")
async def guard(request: Request, call_next):
    origin = request.headers.get("origin")
    if request.method in ("POST", "PUT", "DELETE") and origin and origin not in ORIGINS:
        return JSONResponse({"detail": "Origin not allowed."}, status_code=403)
    try:
        return await call_next(request)
    except Exception:
        logging.exception("Unhandled error")
        return JSONResponse({"detail": "Something went wrong."}, status_code=500)


app.add_middleware(
    CORSMiddleware,
    allow_origins=ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["Content-Type"],
)


class Login(BaseModel):
    identity: str
    password: str


class NewTransaction(BaseModel):
    kind: Literal["in", "out"]
    amount: Decimal = Field(ge=Decimal("0.005"), lt=Decimal("1000000000"))
    date: dt.date
    description: Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)] = ""
    category: str

    @model_validator(mode="after")
    def check_category(self):
        if self.category not in CATEGORIES[self.kind]:
            raise ValueError("Invalid category")
        return self


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    token = request.cookies.get("session", "")
    session = db.get(LoginSession, hash_token(token))
    if not session or session.expires_at < time.time():
        raise HTTPException(401, "Please sign in.")
    user = db.get(User, session.user_id)
    if not user:
        raise HTTPException(401, "Please sign in.")
    return user


def to_json(t: Transaction) -> dict:
    return {"id": t.id, "description": t.description, "category": t.category,
            "amount": t.amount_cents / 100, "date": t.date.isoformat()}


def month_rows(db: Session, user: User, month: str):
    year, number = map(int, month.split("-"))
    first = dt.date(year, number, 1)
    last = dt.date(year, number, calendar.monthrange(year, number)[1])
    query = (select(Transaction)
             .where(Transaction.user_id == user.id,
                    Transaction.date.between(first, last))
             .order_by(Transaction.date.desc(), Transaction.created_at.desc()))
    return db.scalars(query).all()


@app.post("/api/login")
def login(body: Login, request: Request, response: Response, db: Session = Depends(get_db)):
    # shortcut: behind a proxy every visitor shares one IP; read the real one before deploying
    ip = request.client.host if request.client else "unknown"
    # Count the attempt before the slow password check.
    if not try_attempt(ip):
        raise HTTPException(429, "Too many attempts. Try again later.")
    user = db.scalar(select(User).where(User.identity == body.identity.strip()))
    valid = verify_password(body.password, user.password_hash if user else DUMMY_HASH)
    if not user or not valid:
        raise HTTPException(401, "Incorrect username or password.")
    token = secrets.token_urlsafe(32)
    db.execute(delete(LoginSession).where(LoginSession.expires_at < time.time()))
    db.add(LoginSession(token_hash=hash_token(token), user_id=user.id,
                        expires_at=time.time() + TTL))
    db.commit()
    response.set_cookie("session", token, max_age=TTL, httponly=True,
                        secure=COOKIE_SECURE, samesite="strict")
    clear_failures(ip)  # correct password: forget earlier attempts
    return {"ok": True}


@app.post("/api/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    token_hash = hash_token(request.cookies.get("session", ""))
    db.execute(delete(LoginSession).where(LoginSession.token_hash == token_hash))
    db.commit()
    response.delete_cookie("session")
    return {"ok": True}


@app.get("/api/me")
def me(user: User = Depends(current_user)):
    return {"user": user.identity, "currency": user.currency}


@app.get("/api/currency/{code}")
def currency(code: str, user: User = Depends(current_user)):
    return get_rate(code)


@app.get("/api/transactions/months")
def months(user: User = Depends(current_user), db: Session = Depends(get_db)):
    dates = db.scalars(select(Transaction.date).where(Transaction.user_id == user.id))
    return sorted({d.isoformat()[:7] for d in dates}, reverse=True)


@app.get("/api/transactions/export")
def export(month: Month, currency: str = "USD",
           user: User = Depends(current_user), db: Session = Depends(get_db)):
    rate = Decimal(str(get_rate(currency)["rate"]))


    def safe(text: str) -> str:
        return "'" + text if text.startswith(("=", "+", "-", "@", "\t", "\r")) else text

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["date", "description", "category", f"amount ({currency})"])
    for t in month_rows(db, user, month):
        amount = (Decimal(t.amount_cents) / 100 * rate).quantize(
            Decimal("0.01"), ROUND_HALF_UP)
        writer.writerow([t.date.isoformat(), safe(t.description), safe(t.category),
                         f"{amount:.2f}"])
    headers = {"Content-Disposition": f'attachment; filename="transactions-{month}.csv"'}
    return Response(output.getvalue(), media_type="text/csv", headers=headers)


@app.get("/api/transactions")
def list_transactions(
    month: Annotated[str | None, Query(pattern=r"^[1-9]\d{3}-(0[1-9]|1[0-2])$")] = None,
    limit: Annotated[int | None, Query(ge=1, le=100)] = None,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    if month:
        rows = month_rows(db, user, month)[:limit]
    elif limit:
        query = (select(Transaction)
                 .where(Transaction.user_id == user.id)
                 .order_by(Transaction.date.desc(), Transaction.created_at.desc())
                 .limit(limit))
        rows = db.scalars(query).all()
    else:
        raise HTTPException(422, "Provide a month or a limit.")
    return [to_json(t) for t in rows]


@app.post("/api/transactions")
def create(body: NewTransaction, user: User = Depends(current_user),
           db: Session = Depends(get_db)):
    cents = int((body.amount * 100).quantize(Decimal(1), ROUND_HALF_UP))
    transaction = Transaction(
        id=uuid.uuid4().hex, user_id=user.id, date=body.date,
        description=body.description, category=body.category,
        amount_cents=cents if body.kind == "in" else -cents,
        created_at=time.time(),
    )
    db.add(transaction)
    db.commit()
    return to_json(transaction)


@app.delete("/api/transactions/{transaction_id}")
def remove(transaction_id: str, user: User = Depends(current_user),
           db: Session = Depends(get_db)):
    transaction = db.get(Transaction, transaction_id)
    if not transaction or transaction.user_id != user.id:
        raise HTTPException(404, "Transaction not found.")
    db.delete(transaction)
    db.commit()
    return {"ok": True}

def shift(month: str, step: int) -> str:
    year, number = map(int, month.split("-"))
    year, index = divmod(year * 12 + number - 1 + step, 12)
    return f"{year:04d}-{index + 1:02d}"


def stats(db: Session, user: User, month: str) -> dict:
    amounts = [t.amount_cents for t in month_rows(db, user, month)]
    income = sum(a for a in amounts if a > 0)
    expenses = -sum(a for a in amounts if a < 0)
    year, number = map(int, month.split("-"))
    last = dt.date(year, number, calendar.monthrange(year, number)[1])
    balance = db.scalar(
        select(func.coalesce(func.sum(Transaction.amount_cents), 0))
        .where(Transaction.user_id == user.id, Transaction.date <= last)) or 0
    return {"balance": balance / 100, "income": income / 100,
            "expenses": expenses / 100,
            "savingsRate": (income - expenses) / income * 100 if income else 0}


@app.get("/api/summary")
def summary(month: Month, user: User = Depends(current_user),
            db: Session = Depends(get_db)):
    now = stats(db, user, month)
    before = stats(db, user, shift(month, -1))
    change = {
        key: round((now[key] - before[key]) / abs(before[key]) * 100, 1)
        if before[key] else None
        for key in now
    }
    return {**now, "change": change}


@app.get("/api/reports/trend")
def trend(end: Month, months: Annotated[int, Query(ge=1, le=24)] = 6,
          user: User = Depends(current_user), db: Session = Depends(get_db)):
    keys = [shift(end, -i) for i in reversed(range(months))]
    return [{"month": k, "expenses": stats(db, user, k)["expenses"]} for k in keys]


@app.get("/api/reports/categories")
def categories(month: Month, user: User = Depends(current_user),
               db: Session = Depends(get_db)):
    totals: dict[str, int] = {}
    for t in month_rows(db, user, month):
        if t.amount_cents < 0:
            totals[t.category] = totals.get(t.category, 0) - t.amount_cents
    ordered = sorted(totals.items(), key=lambda item: item[1], reverse=True)
    return [{"category": c, "amount": cents / 100} for c, cents in ordered]


DEFAULT_LIMITS = {"Food & Snacks": 6000, "Transport": 3000, "Bills": 9000,
                  "Selfcare": 1500, "Family": 4000, "Money Transfer": 2000, "Other": 2000}


class BudgetLimit(BaseModel):
    limit: Decimal = Field(ge=Decimal("0.01"), lt=Decimal("1000000000"))


@app.get("/api/budgets")
def list_budgets(month: Month, user: User = Depends(current_user),
                 db: Session = Depends(get_db)):
    saved = {b.category: b.limit_cents for b in
             db.scalars(select(Budget).where(Budget.user_id == user.id))}
    spent: dict[str, int] = {}
    for t in month_rows(db, user, month):
        if t.amount_cents < 0:
            spent[t.category] = spent.get(t.category, 0) - t.amount_cents
    
    inr_rate = get_rate("INR")["rate"]
    user_rate = get_rate(user.currency)["rate"]
    
    return [{"category": c, "limit": saved.get(c, convert(default * 100 , inr_rate, user_rate, user.currency)) / 100,
             "spent": spent.get(c, 0) / 100}
            for c, default in DEFAULT_LIMITS.items()]


@app.put("/api/budgets/{category}")
def set_budget(category: str, body: BudgetLimit,
               user: User = Depends(current_user), db: Session = Depends(get_db)):
    if category not in DEFAULT_LIMITS:
        raise HTTPException(404, "Category not found.")
    cents = int((body.limit * 100).quantize(Decimal(1), ROUND_HALF_UP))
    db.merge(Budget(user_id=user.id, category=category, limit_cents=cents))
    db.commit()
    return {"ok": True}

class CurrencyChange(BaseModel):
    currency: str

@app.put("/api/settings/currency")
def change_currency(body: CurrencyChange, user: User = Depends(current_user),
                    db: Session = Depends(get_db)):
    
    # 1. same currency as user.currency? return {"currency": ...} without changes
    if body.currency == user.currency:
        return {"currency":body.currency}
    
    # 2. old = get_rate(user.currency)["rate"], and the same for the new one
    new = get_rate(body.currency)["rate"]
    old = get_rate(user.currency)["rate"]
    
    # 3. for each of THIS user's transactions:
    #        t.amount_cents = convert(...)
    transactions = db.scalars(select(Transaction).where(Transaction.user_id == user.id))
    for t in transactions:
        t.amount_cents = convert(t.amount_cents, old, new, body.currency)
    
    budgets = db.scalars(select(Budget).where(Budget.user_id == user.id))
    for b in budgets:
        b.limit_cents = convert(b.limit_cents, old, new, body.currency)           
                                     
    # 4. set user.currency to the new one
    user.currency = body.currency
    
    # 5. db.commit()   <- once, after the loop
    db.commit()
    
    # 6. return {"currency": ...}
    return {"currency": body.currency}
    
@app.delete("/api/budgets")
def reset_budgets(user: User = Depends(current_user), db: Session = Depends(get_db)):
    db.execute(delete(Budget).where(Budget.user_id == user.id))
    db.commit()
    return {"ok": True}
