import os

# Settings for the tests only. They must be set BEFORE the server code is imported.
# The tests use their own Postgres and Redis databases, so real data is never touched.
os.environ["POSTGRES_DB"] = "dosely_test"
os.environ["REDIS_DB"] = "1"
os.environ["SECRET_KEY"] = "test-secret-only-for-tests-0123456789abcdef"

from sqlalchemy import text

from server.cache import get_redis
from server.database import DB_NAME, engine

# Safety check: never wipe a database that is not the test database.
assert DB_NAME == "dosely_test", f"Tests must use dosely_test, not {DB_NAME}"

# Start every test run from empty: delete the whole test schema with all its tables
# (so new tables never need to be added here), and make it again, empty...
with engine.begin() as conn:
    conn.execute(text("DROP SCHEMA public CASCADE"))
    conn.execute(text("CREATE SCHEMA public"))

# ...and clear the test cache.
get_redis().flushdb()
