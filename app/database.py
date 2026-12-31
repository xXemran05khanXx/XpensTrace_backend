import datetime as dt
import os

from sqlalchemy import ForeignKey, Index, create_engine, BigInteger
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column


URL = os.getenv("DATABASE_URL", "sqlite:///./xpenstrace.db")
connect_args = {"check_same_thread": False} if URL.startswith("sqlite") else {}
engine = create_engine(URL, connect_args=connect_args)


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    identity: Mapped[str] = mapped_column(unique=True)
    password_hash: Mapped[str]
    currency: Mapped[str] = mapped_column(default="INR")


class LoginSession(Base):
    __tablename__ = "sessions"
    token_hash: Mapped[str] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    expires_at: Mapped[float]


class Transaction(Base):
    __tablename__ = "transactions"
    __table_args__ = (Index("ix_user_date", "user_id", "date"),)
    id: Mapped[str] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    date: Mapped[dt.date]
    description: Mapped[str]
    category: Mapped[str]
    amount_cents: Mapped[int] = mapped_column(type_=BigInteger)
    created_at: Mapped[float]


class Budget(Base):
    __tablename__ = "budgets"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    category: Mapped[str] = mapped_column(primary_key=True)
    limit_cents: Mapped[int] = mapped_column(BigInteger)


def get_db():
    with Session(engine) as db:
        yield db
