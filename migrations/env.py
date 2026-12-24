# Alembic runs this file for every command, to learn how to reach our database.
import logging

from alembic import context

from server.database import engine, wait_for_setup_lock
from server.models import Base

# When Alembic is run from the terminal, print which migrations run.
# When the server runs it, the server's own logging settings stay as they are.
if context.config.cmd_opts is not None:
    logging.basicConfig(format="%(message)s")
    logging.getLogger("alembic.runtime.migration").setLevel(logging.INFO)
    logging.getLogger("alembic.autogenerate").setLevel(logging.INFO)

if context.is_offline_mode():
    raise SystemExit("--sql is not set up here. Run the command without it.")

# Everything below is one transaction: if a migration fails, nothing is changed.
with engine.begin() as conn:
    # If two servers start at once, the second waits here until the first has finished.
    wait_for_setup_lock(conn)
    # target_metadata = the tables in models.py. Alembic compares them with the
    # real database to write a new migration ("alembic revision --autogenerate").
    context.configure(connection=conn, target_metadata=Base.metadata)
    context.run_migrations()
