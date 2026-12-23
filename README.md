# Trufati

*Trufati (תרופתי) is Hebrew for "my medicine".*

A medication tracker, built fully in Python.
Scan the NFC tag on a medicine bottle and the drug, with that bottle's expiry date, is added to your personal list. You only type your dose.
Then tap "I took it", see your history, and get alerts before a drug expires.

**Version 1** = accounts and login, scan to add/remove a drug, "I took it", history, expiry alerts.
(In V1 you "scan" by typing the tag code, for example `NFC-001`.)

**Version 2** = dangerous mix warnings, pills left and a shopping list, reminders with a pop-up, a daily log, and a new home screen.

**Medicine search** = find 120 common medicines by active ingredient, brand name or Hebrew name ("Tylenol", "Acamol" and "אקמול" all find Paracetamol), and add one without a tag by picking the expiry date in a calendar.

| Login | My meds | Scan | Alerts | History |
|---|---|---|---|---|
| ![](docs/screenshots/login.png) | ![](docs/screenshots/my-meds.png) | ![](docs/screenshots/scan.png) | ![](docs/screenshots/alerts.png) | ![](docs/screenshots/history.png) |

## Built with

- **FastAPI** server with the **SQLAlchemy** ORM on **PostgreSQL** (`psycopg` 3 driver)
- **Redis** cache for the scan lookup (kept 24 hours), and a login limit: after 5 wrong passwords, that email waits up to 15 minutes
- **Docker Compose** runs Postgres, Redis and the API together
- Passwords hashed with **Argon2** (`pwdlib`), login with **JWT** tokens (`pyjwt`)
- **Flet** app (Python UI) that talks to the server with `httpx`
- Tests with **pytest**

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
| POST | `/my-medications` | yes | Add a scanned bottle to my list (I send my dose, and in V2 how many pills are in it) |
| DELETE | `/my-medications/{id}` | yes | Remove a drug from my list |
| POST | `/my-medications/{id}/take` | yes | "I took it" (V2: one pill less) |
| PUT | `/my-medications/{id}/pills` | yes | V2: set how many pills are left (after counting or a refill) |
| GET | `/history` | yes | Everything I did, newest first |
| GET | `/alerts/expiry` | yes | My drugs that expire within 30 days, or already expired |
| GET | `/alerts/interactions` | yes | V2: risky drug pairs in my list, most dangerous first |
| GET | `/shopping-list` | yes | V2: my drugs with 7 pills or fewer, or expiring within 30 days, plus what I typed in |
| POST | `/shopping-list` | yes | V2: add something to buy |
| DELETE | `/shopping-list/{id}` | yes | V2: "Bought it", remove a typed-in item |
| GET | `/reminders` | yes | V2: all my reminders |
| POST | `/reminders` | yes | V2: add a reminder (drug, time like `08:00`, week days) |
| DELETE | `/reminders/{id}` | yes | V2: remove a reminder |
| GET | `/reminders/today?tz=Asia/Jerusalem` | yes | V2: today's reminders, each taken, due or upcoming |
| GET | `/reminders/due?tz=Asia/Jerusalem` | yes | V2: only the due ones. The app asks this every minute and shows a pop-up |
| GET | `/daily-log/{day}?tz=Asia/Jerusalem` | yes | V2: one day: my mood, my note, and each reminder taken or missed |
| PUT | `/daily-log/{day}` | yes | V2: save the day's mood (1-5) and note |

**V2 dangerous mix warnings:** `/scan` and `POST /my-medications` also return `warnings`: the drugs in my list that are risky with this one.
The demo pairs are in `server/seed.py` (try NFC-006 Aspirin and NFC-007 Warfarin). They are a small demo list, not medical advice.

**Where the medicine list comes from:** the names and uses in `server/medicines.csv` come from [Israel's Ministry of Health drug registry](https://registries.health.gov.il/Medicines). Each line has a registration number, so it can be checked there. International names were checked in [RxNorm](https://www.nlm.nih.gov/research/umls/rxnorm/).
