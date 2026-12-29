"""Login rate limiter: block an IP after too many failed logins."""

import time


# --- Settings ---
MAX_FAILURES = 5       # failed logins allowed before blocking
WINDOW = 15 * 60       # only failures from the last 15 minutes count (in seconds)


# --- Storage ---
# For each IP, the times it failed: {"1.2.3.4": [time1, time2]}
# Kept in memory, so it is emptied when the server restarts.
failures: dict[str, list[float]] = {}


# --- Functions ---
# "now" is normally left empty; tests pass it in to pretend time has moved.

def check_rate(ip: str, now: float | None = None) -> bool:
    """Return True if this IP is blocked."""
    if now is None:
        now = time.time()

    times = failures.get(ip, [])                          # empty list for a new IP
    recent = [t for t in times if now - t < WINDOW]       # drop old failures
    failures[ip] = recent

    return len(recent) >= MAX_FAILURES


def record_failure(ip: str, now: float | None = None) -> None:
    """Remember one failed login for this IP."""
    if now is None:
        now = time.time()

    failures.setdefault(ip, []).append(now)               # creates the list if needed


def clear_failures(ip: str) -> None:
    """Forget this IP's failures (used after a successful login)."""
    failures.pop(ip, None)                                # no error if IP is unknown
