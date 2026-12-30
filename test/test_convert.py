from app.helpers.convert import convert

# convert(cents, old_rate, new_rate, new_currency); amounts are in hundredths

# USD -> INR: rounded to whole rupees, and an expense stays negative
assert convert(-107, 1, 93.58, "INR") == -10000

# USD -> EUR: keeps cents
assert convert(1000, 1, 0.92, "EUR") == 920

# INR -> USD: converts back the other way
assert convert(2000, 93.58, 1, "USD") == 21

# USD -> JPY: whole yen
assert convert(1000, 1, 150.4, "JPY") == 150400
assert convert(-1000, 1, 150.4, "JPY") == -150400

# exactly half a rupee rounds away from zero, for income and expense
assert convert(50, 1, 1, "INR") == 100
assert convert(-50, 1, 1, "INR") == -100

# zero stays zero
assert convert(0, 1, 93.58, "INR") == 0

print("All convert tests passed")
