import os

import redis
from dotenv import load_dotenv

load_dotenv()

# Keep cached data for 24 hours (in seconds).
CACHE_SECONDS = 24 * 60 * 60


def get_redis():
    # Connect to Redis. decode_responses gives us text instead of bytes.
    # Online, the host gives us one full address (it can include a password).
    if os.environ.get("REDIS_URL"):
        return redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)
    return redis.Redis(
        host=os.environ.get("REDIS_HOST", "localhost"),
        port=int(os.environ.get("REDIS_PORT", "6379")),
        # Redis has 16 small databases (0-15). The app uses 0, the tests use 1.
        db=int(os.environ.get("REDIS_DB", "0")),
        decode_responses=True,
    )
