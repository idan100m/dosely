import os
from pathlib import Path

from alembic import command
from alembic.config import Config
from dotenv import load_dotenv
from sqlalchemy import URL, create_engine, func, select
from sqlalchemy.orm import sessionmaker

# Read the .env file into environment variables.
load_dotenv()

# Where Postgres is and how to log in. The values come from .env.
DB_HOST = os.environ.get("POSTGRES_HOST", "localhost")
DB_PORT = os.environ.get("POSTGRES_PORT", "5432")
DB_NAME = os.environ.get("POSTGRES_DB", "dosely")
DB_USER = os.environ.get("POSTGRES_USER", "dosely")
DB_PASSWORD = os.environ.get("POSTGRES_PASSWORD")
# "prefer" = use encryption if Postgres offers it. Online we set "require".
DB_SSLMODE = os.environ.get("POSTGRES_SSLMODE", "prefer")

# The engine knows how to reach Postgres. It keeps a few connections open
# and reuses them (a "connection pool"), which is faster than a new one each time.
engine = create_engine(
    URL.create(
        "postgresql+psycopg",  # talk to Postgres with the psycopg 3 driver
        username=DB_USER,
        password=DB_PASSWORD,
        host=DB_HOST,
        port=int(DB_PORT),
        database=DB_NAME,
    ),
    # Check that a kept connection still works before using it again.
    pool_pre_ping=True,
    # V2: save and read times in UTC, so reminders can be shown
    # in each user's own time zone.
    connect_args={"options": "-c timezone=UTC", "sslmode": DB_SSLMODE},
)

# SessionLocal() opens a session: our "conversation" with the database.
SessionLocal = sessionmaker(engine)


def get_db():
    # Any route that asks for this gets its own session. "with" always closes it
    # at the end, also after an error. What was not committed is thrown away.
    with SessionLocal() as db:
        yield db


# Alembic's settings file, in the project's main folder.
ALEMBIC_INI = Path(__file__).parent.parent / "alembic.ini"

# Any number works, as long as everybody who takes this lock uses the same one.
SETUP_LOCK = 1


def wait_for_setup_lock(conn):
    # Two servers can start at the same moment on the same database. Without a lock,
    # both see "this drug is missing" and both add it. With it, the second one waits here.
    # Postgres frees the lock by itself when the transaction ends.
    conn.execute(select(func.pg_advisory_xact_lock(SETUP_LOCK)))


def run_migrations():
    # Bring the database up to date: run every file in migrations/versions that did not
    # run on it yet. Alembic remembers the last one in a table called alembic_version.
    # The lock above is taken in migrations/env.py.
    command.upgrade(Config(ALEMBIC_INI), "head")


if __name__ == "__main__":
    run_migrations()
    print("The database is up to date!")
