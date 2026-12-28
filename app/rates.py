import datetime as dt
import json
import logging
import time
from decimal import Decimal
from urllib.request import Request, urlopen

from fastapi import HTTPException

CURRENCIES = {"USD", "EUR", "GBP", "INR", "CAD", "AUD", "JPY", "CHF", "NZD", "SGD"}
CACHE: dict[str, tuple[float, dict]] = {}
TTL = 60 * 60


def get_rate(code: str) -> dict:
    if code not in CURRENCIES:
        raise HTTPException(422, "Unsupported currency.")
    if code == "USD":
        return {"currency": "USD", "rate": 1, "date": dt.date.today().isoformat()}

    cached = CACHE.get(code)
    if cached and time.time() - cached[0] < TTL:
        return cached[1]

    url = f"https://api.frankfurter.dev/v1/latest?base=USD&symbols={code}"
    try:
        request = Request(url, headers={"User-Agent": "XpensTrace/1.0"})
        with urlopen(request, timeout=5) as response:
            data = json.load(response, parse_float=Decimal)
        result = {"currency": code, "rate": float(data["rates"][code]),
                  "date": data["date"]}
    except Exception:
        logging.exception("Exchange rate request failed")
        if cached:
            return cached[1]  # an older rate is better than a blank page
        raise HTTPException(502, "Exchange rate is unavailable. Try again later.")

    CACHE[code] = (time.time(), result)
    return result
