# Trufati

*Trufati (תרופתי) is Hebrew for "my medicine".*

**Live demo: [trufati.onrender.com](https://trufati.onrender.com)**
(It runs on a free server that sleeps when nobody uses it, so the first visit can take about a minute.)

A medication tracker, built fully in Python: a FastAPI server with PostgreSQL and Redis, and a web app on top of it.
Add your medicines, tap "I took it", and see what expires soon, what is running low and which mixes are risky.

![The home screen on a computer](docs/screenshots/home-computer.png)

## What it does

- **Medicine search:** find 120 common medicines by active ingredient, brand name or Hebrew name ("Tylenol", "Acamol" and "אקמול" all find Paracetamol), and add one by picking its expiry date in a calendar.
- **Tag codes:** every demo bottle has a tag code. The code fills in the medicine and that bottle's expiry date. For now you type the code (for example `NFC-001`). Reading a real NFC tag with the phone is not built yet.
- **Warnings:** risky mixes, and medicines that expire within 30 days.
- **Pills left and a shopping list:** low or expiring medicines are added to the list by themselves.
- **Reminders and a daily log:** a pop-up when it is time for a dose (while the app is open), and a mood and a note for each day.
- **Accounts and history:** each user sees only their own medicines, and everything they did.

| Search | My meds | Scan | Alerts | Reminders |
|---|---|---|---|---|
| ![](docs/screenshots/search.png) | ![](docs/screenshots/my-meds.png) | ![](docs/screenshots/scan.png) | ![](docs/screenshots/alerts.png) | ![](docs/screenshots/reminders.png) |

To try it, sign up, add `NFC-006`, and then scan `NFC-007` to see a mix warning. It is a demo, so please don't use it for your real medicines.

## Built with

- **FastAPI** server with the **SQLAlchemy** ORM on **PostgreSQL** (`psycopg` 3 driver)
- **Alembic** migrations for every change to the tables
- **Redis** cache for the scan lookup (kept 24 hours), and a login limit: after 5 wrong passwords, that email waits up to 15 minutes
- **Docker Compose** runs Postgres, Redis and the API together
- Passwords hashed with **Argon2** (`pwdlib`), login with **JWT** tokens (`pyjwt`)
- **Flet** app (Python UI) that talks to the server with `httpx`
- Tests with **pytest**, run by **GitHub Actions** on every pull request
- Online on **Render**, with the database on **Neon**

## How to run it

You need Docker and Python.

```bash
# 1. Make your settings file and fill in SECRET_KEY and POSTGRES_PASSWORD
cp .env.example .env
python -c "import secrets; print(secrets.token_hex(32))"   # paste this as SECRET_KEY

# 2. Start Postgres, Redis and the API
docker compose up -d --build

# 3. Add the medicines for the search, 7 demo bottles (NFC-001 ... NFC-007) and the risky pairs
docker compose exec api python -m server.seed

# 4. Start the app
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python app/main.py
```

The server's interactive docs are at http://127.0.0.1:8000/docs.

**Starting over:** `docker compose down -v` deletes all the data. Then repeat steps 2 and 3.

## Change the tables

The tables are described in `server/models.py`, and each change to them is a small file in `migrations/versions`.
The server runs the new files by itself when it starts, so the data stays and nobody has to change the database by hand.

```bash
# 1. Change a class in server/models.py, then let Alembic write the migration
alembic revision --autogenerate --rev-id 0002 -m "add drug color"

# 2. Read the new file. Alembic doesn't notice everything, for example a new CHECK on a column

# 3. Run it (or just restart the server)
alembic upgrade head
```

`alembic current` shows which migration the database is on, and `alembic downgrade -1` goes one back.

## Put it online

`start.sh` runs the online version (`web.py`): the app as a web page on `/`, and the API's docs on `/api/docs`.
It works on any host that can build the `Dockerfile` and gives HTTPS. Set the start command to `sh start.sh`, and these variables:

| Variable | Value |
|---|---|
| `SECRET_KEY` | a new random secret, not the one from your computer |
| `POSTGRES_HOST`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB` | from the online Postgres (the direct address, not the pooled one) |
| `POSTGRES_SSLMODE` | `require` |
| `REDIS_URL` | the full Redis address |

## Security

- Passwords are hashed with Argon2. New ones need at least 8 characters, and only 2 are hashed at the same time, to protect the server's memory.
- Every query for personal data filters by the user in the token. Somebody else's id gives `404`.
- Login answers the same, and takes the same time, for a wrong password and an unknown email.
- Every text has a maximum length, and a request over 64 KB is refused (`413`).
- The website sends security headers, and the Docker container does not run as root.

## Run the tests

```bash
docker compose exec postgres createdb -U dosely dosely_test   # once
python -m pytest
```

The database is still called `dosely`, the project's first name.

## API

| Method | Path | Login needed | What it does |
|---|---|---|---|
| POST | `/signup` | no | Create an account |
| POST | `/login` | no | Check email + password, return a token. Too many wrong tries: `429` |
| GET | `/scan/{nfc_code}` | yes | Find the bottle for a tag (drug + expiry date), and say if it is in my list |
| GET | `/my-medications` | yes | My active drugs, with last time taken |
| GET | `/drugs?search=acamol` | yes | Search the medicines by any of their names. Empty search: all of them |
| POST | `/my-medications/from-search` | yes | Add a medicine I found in the search (I send its expiry date) |
| POST | `/my-medications` | yes | Add a scanned bottle to my list (I send my dose and how many pills are in it) |
| DELETE | `/my-medications/{id}` | yes | Remove a drug from my list |
| POST | `/my-medications/{id}/take` | yes | "I took it" (one pill less) |
| PUT | `/my-medications/{id}/pills` | yes | Set how many pills are left (after counting or a refill) |
| GET | `/history` | yes | Everything I did, newest first |
| GET | `/alerts/expiry` | yes | My drugs that expire within 30 days, or already expired |
| GET | `/alerts/interactions` | yes | Risky drug pairs in my list, most dangerous first |
| GET | `/shopping-list` | yes | My drugs with 7 pills or fewer, or expiring within 30 days, plus what I typed in |
| POST | `/shopping-list` | yes | Add something to buy |
| DELETE | `/shopping-list/{id}` | yes | "Bought it", remove a typed-in item |
| GET | `/reminders` | yes | All my reminders |
| POST | `/reminders` | yes | Add a reminder (drug, time like `08:00`, week days) |
| DELETE | `/reminders/{id}` | yes | Remove a reminder |
| GET | `/reminders/today?tz=Asia/Jerusalem` | yes | Today's reminders, each taken, due or upcoming |
| GET | `/reminders/due?tz=Asia/Jerusalem` | yes | Only the due ones. The app asks this every minute and shows a pop-up |
| GET | `/daily-log/{day}?tz=Asia/Jerusalem` | yes | One day: my mood, my note, and each reminder taken or missed |
| PUT | `/daily-log/{day}` | yes | Save the day's mood (1-5) and note |

**Dangerous mix warnings:** `/scan` and `POST /my-medications` also return `warnings`: the drugs in my list that are risky with this one.
The demo pairs are in `server/seed.py` (try NFC-006 Aspirin and NFC-007 Warfarin). They are a small demo list, not medical advice.

**Where the medicine list comes from:** the names and uses in `server/medicines.csv` come from [Israel's Ministry of Health drug registry](https://registries.health.gov.il/Medicines). Each line has a registration number, so it can be checked there. International names were checked in [RxNorm](https://www.nlm.nih.gov/research/umls/rxnorm/).
