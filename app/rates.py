import datetime as dt
import json
import logging
import time
from urllib.request import Request, urlopen

from fastapi import HTTPException

CURRENCIES = {"USD", "EUR", "GBP", "INR", "CAD", "AUD", "JPY", "CHF", "NZD", "SGD"}
SYMBOLS = ",".join(sorted(CURRENCIES - {"USD"}))  
URL = f"https://api.frankfurter.dev/v1/latest?base=USD&symbols={SYMBOLS}"
CACHE: dict[str, tuple[float, dict]] = {}  
TTL = 60 * 60
RETRY_AFTER = 60 
last_failure = 0.0

def load_rates() -> dict:
    """Return every rate: from the cache if fresh, otherwise downloaded."""
    global last_failure
    
    # 1. Get the "all" entry from CACHE.
    cached = CACHE.get("all")
    
    # 2. If there is one and it is younger than TTL, return its data.
    if cached is not None and time.time() - cached[0] < TTL:
        return cached[1]
    
    if time.time() - last_failure < RETRY_AFTER:
        if cached:
            return cached[1]
        raise HTTPException(502, "Exchange rate is unavailable. Try again later.")
    
    # 3. try: download from URL, read the JSON into data.
    try:
        request = Request(URL, headers={"User-Agent": "XpensTrace/1.0"})
        with urlopen(request, timeout= 5) as response:
            data = json.load(response) 
            
    # 4. except: log it. Return the old data if there is any, else raise 502.
    except Exception:
        last_failure = time.time()
        logging.exception("Exchange rate request failed")
        if cached:
            return cached[1]
        raise HTTPException(502, "Exchange rate is unavailable. Try again later.")
        
        
    # 5. Save (time now, data) under "all" and return data.
    CACHE["all"] = (time.time(), data)
    return data


def get_rate(code: str) -> dict:
    """Return one currency's rate against USD."""
    
    # 1. Unknown code: raise 422.
    if code not in CURRENCIES:
        raise HTTPException(422, "Unsupported Currency.")
    
    # 2. USD: return rate 1 with today's date.
    if code == "USD":
      return {"currency": "USD", "rate": 1, "date": dt.date.today().isoformat()} 
   
    # 3. Call load_rates(), then return currency, rate and date for this code.
    data = load_rates()
    
    return {"currency": code, "rate": float(data["rates"][code]), "date": data["date"]}
