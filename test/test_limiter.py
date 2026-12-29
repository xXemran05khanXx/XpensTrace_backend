from app.helpers.limiter import check_rate, record_failure, clear_failures

# 4 failures: allowed
for i in range(4):
    record_failure("a", now=0)
assert not check_rate("a", now=1)

# 5th failure: blocked
record_failure("a", now=0)
assert check_rate("a", now=1)

# another IP is not affected
assert not check_rate("b", now=1)

# after 15 minutes the failures expire
assert not check_rate("a", now=15 * 60)

# a successful login forgets the failures
for _ in range(5):
    record_failure("c", now=0)
clear_failures("c")
assert not check_rate("c", now=1)

clear_failures("never-seen")

print("All limiter tests passed")