import os
import secrets
import time
from datetime import date

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel

ORIGINS = os.getenv("FRONTEND_ORIGINS", "http://localhost:5500").split(",")
ADMIN_IDENTITY = os.environ["ADMIN_IDENTITY"]
ADMIN_PASSWORD = os.environ["ADMIN_PASSWORD"]
COOKIE_SECURE = os.getenv("COOKIE_SECURE", "true") == "true"
TTL = 8 * 60 * 60
SESSIONS: dict[str, float] = {}

app = FastAPI()


@app.middleware("http")
async def guard(request: Request, call_next):
    origin = request.headers.get("origin")
    if request.method in ("POST", "PUT", "DELETE") and origin and origin not in ORIGINS:
        return JSONResponse({"detail": "Origin not allowed."}, status_code=403)
    try:
        return await call_next(request)
    except Exception:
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
    
def current_user(request: Request) -> str:
    if SESSIONS.get(request.cookies.get("session", ""), 0) < time.time():
        raise HTTPException(401, "Please sign in.")
    return ADMIN_IDENTITY

@app.post("/api/login")
def login(body: Login, response: Response):
    user_ok = secrets.compare_digest(body.identity.strip().encode(), ADMIN_IDENTITY.encode())
    password_ok = secrets.compare_digest(body.password.encode(), ADMIN_PASSWORD.encode())
    if not (user_ok and password_ok):
        raise HTTPException(401, "Incorrect username or password.")
    token = secrets.token_urlsafe(32)
    SESSIONS[token] = time.time() + TTL
    response.set_cookie("session", token, max_age=TTL, httponly=True,
                        secure=COOKIE_SECURE, samesite="strict")
    return {"ok": True}

@app.post("/api/logout")
def logout(request: Request, response: Response):
    SESSIONS.pop(request.cookies.get("session", ""), None)
    response.delete_cookie("session")
    return {"ok": True}

@app.get("/api/me")
def me(user: str = Depends(current_user)):
    return {"user": user}

@app.get("/api/currency/{code}")
def currency(code: str, user: str = Depends(current_user)):
    if code != "USD":
        raise HTTPException(503, "Exchange rates are not set up yet.")
    return {"currency": "USD", "rate": 1, "date": date.today().isoformat()}