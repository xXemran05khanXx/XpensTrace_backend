WHOLE_UNITS = {"INR", "JPY"}   


def convert(cents: int, old_rate: float, new_rate: float, new_currency: str) -> int:
   
    # 1. value: the size of cents (ignore the minus), times new_rate, divided by old_rate
    value = abs(cents) * new_rate / old_rate
    
    # 2. step: 100 if new_currency is in WHOLE_UNITS, otherwise 1
    if new_currency in WHOLE_UNITS:
       step = 100
    else:
       step = 1
       
    # 3. rounded: value / step, rounded half up, then times step
    rounded = int(value/step + 0.5 ) * step
    
    # 4. return it, negative if cents was negative
    if cents<0:
        return  -rounded
    else:
        return rounded