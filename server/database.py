import os

import psycopg
from dotenv import load_dotenv
from psycopg.rows import dict_row

# Read the .env file into environment variables.
load_dotenv()

# Where Postgres is and how to log in. The values come from .env.
DB_HOST = os.environ.get("POSTGRES_HOST", "localhost")
DB_PORT = os.environ.get("POSTGRES_PORT", "5432")
DB_NAME = os.environ.get("POSTGRES_DB", "dosely")
DB_USER = os.environ.get("POSTGRES_USER", "dosely")
DB_PASSWORD = os.environ.get("POSTGRES_PASSWORD")


def get_connection():
    # dict_row makes each row work like a dict: row["name"].
    return psycopg.connect(
        host=DB_HOST,
        port=DB_PORT,
        dbname=DB_NAME,
        user=DB_USER,
        password=DB_PASSWORD,
        row_factory=dict_row,
        # V2: save and read times in UTC, so reminders can be shown
        # in each user's own time zone.
        options="-c timezone=UTC",
    )


def create_tables():
    conn = get_connection()
    conn.execute("""
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        name TEXT NOT NULL,
        email TEXT NOT NULL UNIQUE,
        password_hash TEXT NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );

    CREATE TABLE IF NOT EXISTS drugs (
        id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        name TEXT NOT NULL,
        strength TEXT,
        instructions TEXT
    );

    -- One row per real bottle. The NFC tag is on the bottle,
    -- so the bottle knows which drug it holds and when it expires.
    CREATE TABLE IF NOT EXISTS bottles (
        id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        nfc_code TEXT NOT NULL UNIQUE,
        drug_id INTEGER NOT NULL REFERENCES drugs(id),
        expiry_date DATE NOT NULL
    );

    CREATE TABLE IF NOT EXISTS my_medications (
        id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id),
        bottle_id INTEGER NOT NULL REFERENCES bottles(id),
        dose TEXT,
        active INTEGER DEFAULT 1
    );

    CREATE TABLE IF NOT EXISTS doses_taken (
        id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        my_medication_id INTEGER NOT NULL REFERENCES my_medications(id),
        taken_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );

    CREATE TABLE IF NOT EXISTS history (
        id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id),
        action TEXT NOT NULL,
        drug_id INTEGER REFERENCES drugs(id),
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );

    -- V2: pairs of drugs that are dangerous to take together.
    -- Each pair is saved once, with the smaller id first (the CHECK makes sure),
    -- so "A with B" and "B with A" can never both be in the table.
    CREATE TABLE IF NOT EXISTS interactions (
        id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        drug_a_id INTEGER NOT NULL REFERENCES drugs(id),
        drug_b_id INTEGER NOT NULL REFERENCES drugs(id),
        severity TEXT NOT NULL CHECK (severity IN ('high', 'medium', 'low')),
        message TEXT NOT NULL,
        CHECK (drug_a_id < drug_b_id),
        UNIQUE (drug_a_id, drug_b_id)
    );

    -- V2: how many pills are left in the bottle. NULL = the user did not say.
    -- "ADD COLUMN IF NOT EXISTS" adds it to a database made by V1 without losing data.
    ALTER TABLE my_medications
        ADD COLUMN IF NOT EXISTS pills_left INTEGER CHECK (pills_left >= 0);

    -- V2: things the user typed in to buy. Drugs that run low or expire
    -- are added to the list by the server on the fly, so they are not saved here.
    CREATE TABLE IF NOT EXISTS shopping_list (
        id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id),
        item TEXT NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );

    -- V2: "remind me to take this drug at 08:00 on these days".
    -- days holds week days as numbers: 0 = Monday ... 6 = Sunday.
    -- The CHECK makes sure only 0-6 can be saved (<@ means "is inside").
    CREATE TABLE IF NOT EXISTS reminders (
        id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        my_medication_id INTEGER NOT NULL REFERENCES my_medications(id),
        time TIME NOT NULL,
        days INTEGER[] NOT NULL DEFAULT '{0,1,2,3,4,5,6}',
        CHECK (days <@ ARRAY[0,1,2,3,4,5,6] AND cardinality(days) > 0)
    );

    -- V2: one row per user per day: how I feel (1-5) and a note.
    -- UNIQUE (user_id, day) lets the server "insert or update" in one query.
    CREATE TABLE IF NOT EXISTS daily_logs (
        id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id),
        day DATE NOT NULL,
        mood INTEGER CHECK (mood BETWEEN 1 AND 5),
        note TEXT,
        UNIQUE (user_id, day)
    );
    """)
    conn.commit()
    conn.close()


if __name__ == "__main__":
    create_tables()
    print("Tables created!")
