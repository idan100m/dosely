import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError

import server.database
from server.database import ALEMBIC_INI, run_migrations
from server.models import Base


@pytest.fixture
def empty_db(monkeypatch):
    # An empty schema (a separate room for tables) inside the test database, so the
    # tables of the other tests are not touched. While a test uses it, migrations run there.
    engine = create_engine(
        server.database.engine.url,
        connect_args={"options": "-c search_path=migration_test"},
    )
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA IF EXISTS migration_test CASCADE"))
        conn.execute(text("CREATE SCHEMA migration_test"))
    monkeypatch.setattr(server.database, "engine", engine)
    yield engine
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA migration_test CASCADE"))
    engine.dispose()


def checks(engine):
    # Every CHECK rule in the database, as (table, rule).
    with engine.connect() as conn:
        return set(conn.execute(text(
            "SELECT conrelid::regclass::text, pg_get_constraintdef(oid) FROM pg_constraint "
            "WHERE contype = 'c' AND connamespace = current_schema()::regnamespace"
        )).all())


def add_medication(conn):
    # One user with one medicine, saved the way version 1 did it (no pills_left).
    conn.execute(text("INSERT INTO users (name, email, password_hash) VALUES ('Dana', 'd@x.com', 'h')"))
    conn.execute(text("INSERT INTO drugs (name) VALUES ('Aspirin')"))
    conn.execute(text(
        "INSERT INTO bottles (nfc_code, drug_id, expiry_date) VALUES ('NFC-1', 1, '2030-01-01')"
    ))
    conn.execute(text("INSERT INTO my_medications (user_id, bottle_id, dose) VALUES (1, 1, '1 pill')"))


def test_empty_database_gets_every_table(empty_db):
    run_migrations()
    assert set(inspect(empty_db).get_table_names()) == {*Base.metadata.tables, "alembic_version"}


def test_migrations_match_the_models(empty_db):
    # Fails if somebody changes models.py and forgets to write a migration.
    run_migrations()
    command.check(Config(ALEMBIC_INI))
    # "check" doesn't look at CHECK rules, so compare them here.
    from_migrations = checks(empty_db)
    with empty_db.begin() as conn:
        conn.execute(text("DROP SCHEMA migration_test CASCADE"))
        conn.execute(text("CREATE SCHEMA migration_test"))
        Base.metadata.create_all(conn)
    assert from_migrations == checks(empty_db)


def test_database_from_before_alembic_keeps_its_data(empty_db):
    # The online database looked like this: all the tables and data, but no Alembic.
    with empty_db.begin() as conn:
        Base.metadata.create_all(conn)
        add_medication(conn)
        conn.execute(text("UPDATE my_medications SET pills_left = 12"))

    run_migrations()
    run_migrations()  # the second start has nothing left to do

    with empty_db.connect() as conn:
        assert conn.scalar(text("SELECT version_num FROM alembic_version")) == "0001"
        assert conn.execute(text("SELECT dose, pills_left FROM my_medications")).all() == [("1 pill", 12)]


def test_version_1_database_gets_the_new_column_and_tables(empty_db):
    # Version 1 had only these tables, and no pills_left.
    v1 = ["users", "drugs", "bottles", "my_medications", "doses_taken", "history"]
    with empty_db.begin() as conn:
        Base.metadata.create_all(conn, tables=[Base.metadata.tables[name] for name in v1])
        conn.execute(text("ALTER TABLE my_medications DROP COLUMN pills_left"))
        add_medication(conn)

    run_migrations()

    command.check(Config(ALEMBIC_INI))
    with empty_db.connect() as conn:
        assert conn.execute(text("SELECT dose, pills_left FROM my_medications")).all() == [("1 pill", None)]
    with pytest.raises(IntegrityError), empty_db.begin() as conn:
        conn.execute(text("UPDATE my_medications SET pills_left = -1"))
