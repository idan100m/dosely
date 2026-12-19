import os

# Settings for the tests only. They must be set BEFORE the server code is imported.
# The tests use their own Postgres and Redis databases, so real data is never touched.
os.environ["POSTGRES_DB"] = "dosely_test"
os.environ["REDIS_DB"] = "1"
os.environ["SECRET_KEY"] = "test-secret-only-for-tests-0123456789abcdef"

from server.cache import get_redis
from server.database import get_connection

# Start every test run from empty: delete the old test tables...
conn = get_connection()
conn.execute(
    "DROP TABLE IF EXISTS interactions, history, doses_taken, my_medications, "
    "bottles, drugs, users"
)
conn.commit()
conn.close()

# ...and clear the test cache.
get_redis().flushdb()
