import json
from datetime import date, datetime, time, timedelta, timezone
from typing import Annotated
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import psycopg
from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, Field

from server.cache import CACHE_SECONDS, get_redis
from server.database import get_connection, create_tables
from server.security import (
    create_token,
    get_current_user_id,
    hash_password,
    verify_password,
)

# A drug shows an expiry alert when it expires within this many days.
EXPIRY_ALERT_DAYS = 30
# V2: a drug goes on the shopping list when this many pills or fewer are left.
LOW_PILLS = 7
# V2: a dose taken up to this many minutes before a reminder still counts for it.
EARLY_MINUTES = 60

app = FastAPI(title="Dosely")
create_tables()
redis_client = get_redis()

# ---------- Data the app sends to the server ----------


class SignupData(BaseModel):
    name: str
    email: str
    password: str


class LoginData(BaseModel):
    email: str
    password: str


class AddMedicationData(BaseModel):
    nfc_code: str
    dose: str | None = None  # optional, e.g. "1 tablet"
    pills_left: int | None = Field(default=None, ge=0)  # V2, optional, e.g. 30


class PillsData(BaseModel):
    pills_left: int = Field(ge=0)  # ge=0: FastAPI refuses negative numbers with 422


class ShoppingItemData(BaseModel):
    item: str = Field(min_length=1)


# A week day: 0 = Monday ... 6 = Sunday.
WeekDay = Annotated[int, Field(ge=0, le=6)]


class DailyLogData(BaseModel):
    mood: int | None = Field(default=None, ge=1, le=5)  # 1 = bad ... 5 = great
    note: str | None = None


class ReminderData(BaseModel):
    my_medication_id: int
    time: time  # Pydantic turns "08:00" into a time object, and refuses "25:00"
    days: list[WeekDay] = Field(default=[0, 1, 2, 3, 4, 5, 6], min_length=1)


# ---------- Small helper ----------


def add_history(conn, user_id: int, action: str, drug_id: int):
    conn.execute(
        "INSERT INTO history (user_id, action, drug_id) VALUES (%s, %s, %s)",
        (user_id, action, drug_id),
    )


# ---------- Accounts ----------


@app.post("/signup", status_code=201)
def signup(data: SignupData):
    conn = get_connection()
    try:
        conn.execute(
            "INSERT INTO users (name, email, password_hash) VALUES (%s, %s, %s)",
            (data.name, data.email, hash_password(data.password)),
        )
        conn.commit()
    except psycopg.errors.UniqueViolation:
        raise HTTPException(status_code=400, detail="Email already registered")
    finally:
        conn.close()
    return {"message": "User created"}


@app.post("/login")
def login(data: LoginData):
    conn = get_connection()
    user = conn.execute(
        "SELECT id, name, password_hash FROM users WHERE email = %s", (data.email,)
    ).fetchone()
    conn.close()
    # Same message for "no such email" and "wrong password",
    # so nobody can find out which emails are registered.
    if user is None or not verify_password(data.password, user["password_hash"]):
        raise HTTPException(status_code=401, detail="Wrong email or password")
    return {
        "access_token": create_token(user["id"]),
        "token_type": "bearer",
        "name": user["name"],
    }


# ---------- Dangerous mix warnings (V2) ----------

# Sort warnings so the most dangerous come first.
SEVERITY_ORDER = "CASE i.severity WHEN 'high' THEN 1 WHEN 'medium' THEN 2 ELSE 3 END"


def mix_warnings(conn, user_id: int, drug_id: int):
    # Is this drug risky with any drug already in my list?
    # Pairs are saved smaller id first, so LEAST/GREATEST puts
    # (this drug, my drug) in the same order as the table.
    rows = conn.execute(
        f"""
        SELECT DISTINCT d.name AS with_drug, i.severity, i.message, {SEVERITY_ORDER} AS rank
        FROM my_medications m
        JOIN bottles b ON b.id = m.bottle_id
        JOIN drugs d ON d.id = b.drug_id
        JOIN interactions i
          ON i.drug_a_id = LEAST(%s, b.drug_id) AND i.drug_b_id = GREATEST(%s, b.drug_id)
        WHERE m.user_id = %s AND m.active = 1
        ORDER BY rank
        """,
        (drug_id, drug_id, user_id),
    ).fetchall()
    return [
        {"with_drug": r["with_drug"], "severity": r["severity"], "message": r["message"]}
        for r in rows
    ]


# ---------- Scan a tag ----------


def find_bottle(conn, nfc_code: str):
    # First look in Redis. It keeps data in memory, so it answers faster than Postgres.
    key = f"bottle:{nfc_code}"
    cached = redis_client.get(key)
    if cached is not None:
        return json.loads(cached)
    # Not in Redis yet: ask Postgres.
    # The tag is on the bottle. JOIN drugs to also get the drug's name and info.
    bottle = conn.execute(
        """
        SELECT b.id AS bottle_id, b.nfc_code, b.expiry_date,
               d.id AS drug_id, d.name, d.strength, d.instructions
        FROM bottles b
        JOIN drugs d ON d.id = b.drug_id
        WHERE b.nfc_code = %s
        """,
        (nfc_code,),
    ).fetchone()
    if bottle is None:
        conn.close()
        raise HTTPException(status_code=404, detail="Unknown tag")

    # Save it in Redis for next time. JSON has no date type,
    # so default=str turns the expiry date into text.
    redis_client.set(key, json.dumps(bottle, default=str), ex=CACHE_SECONDS)
    return bottle


@app.get("/scan/{nfc_code}")
def scan(nfc_code: str, user_id: int = Depends(get_current_user_id)):
    conn = get_connection()
    bottle = find_bottle(conn, nfc_code)
    mine = conn.execute(
        "SELECT id FROM my_medications WHERE user_id = %s AND bottle_id = %s AND active = 1",
        (user_id, bottle["bottle_id"]),
    ).fetchone()
    # Warn before the user adds it, if it is risky with a drug they already take.
    # (A drug is never risky with itself, so a bottle already in my list gives no warning.)
    warnings = mix_warnings(conn, user_id, bottle["drug_id"])
    conn.close()
    # my_medication_id tells the app what to offer:
    # None -> "Add to my list", a number -> "Remove from my list".
    return {
        "bottle": dict(bottle),
        "my_medication_id": mine["id"] if mine else None,
        "warnings": warnings,
    }


# ---------- My medications ----------


@app.get("/my-medications")
def list_my_medications(user_id: int = Depends(get_current_user_id)):
    conn = get_connection()
    rows = conn.execute(
        """
        SELECT m.id, m.dose, m.pills_left, b.nfc_code, b.expiry_date, d.name, d.strength, d.instructions,
               (SELECT MAX(taken_at) FROM doses_taken WHERE my_medication_id = m.id) AS last_taken
        FROM my_medications m
        JOIN bottles b ON b.id = m.bottle_id
        JOIN drugs d ON d.id = b.drug_id
        WHERE m.user_id = %s AND m.active = 1
        ORDER BY b.expiry_date
        """,
        (user_id,),
    ).fetchall()
    conn.close()
    return [dict(row) for row in rows]


@app.post("/my-medications", status_code=201)
def add_my_medication(
    data: AddMedicationData, user_id: int = Depends(get_current_user_id)
):
    conn = get_connection()
    bottle = find_bottle(conn, data.nfc_code)
    already = conn.execute(
        "SELECT id FROM my_medications WHERE user_id = %s AND bottle_id = %s AND active = 1",
        (user_id, bottle["bottle_id"]),
    ).fetchone()
    if already:
        conn.close()
        raise HTTPException(
            status_code=400, detail="This bottle is already in your list"
        )
    # Check the mix BEFORE adding, so the drug is not compared with itself.
    # We still add it: the user and their doctor decide, the app only warns.
    warnings = mix_warnings(conn, user_id, bottle["drug_id"])
    # We save only bottle_id. The expiry date stays in the bottles table,
    # so it is stored in one place only.
    # RETURNING id gives back the id Postgres made for the new row.
    new = conn.execute(
        "INSERT INTO my_medications (user_id, bottle_id, dose, pills_left) "
        "VALUES (%s, %s, %s, %s) RETURNING id",
        (user_id, bottle["bottle_id"], data.dose, data.pills_left),
    ).fetchone()
    add_history(conn, user_id, "added", bottle["drug_id"])
    conn.commit()
    conn.close()
    return {"id": new["id"], "warnings": warnings}


def get_my_medication(conn, medication_id: int, user_id: int):
    # Find the medication only if it belongs to this user and is still active.
    # Another user's id gives 404, so nobody can touch someone else's list.
    # JOIN bottles to also get drug_id, which the history needs.
    row = conn.execute(
        """
        SELECT m.id, b.drug_id
        FROM my_medications m
        JOIN bottles b ON b.id = m.bottle_id
        WHERE m.id = %s AND m.user_id = %s AND m.active = 1
        """,
        (medication_id, user_id),
    ).fetchone()
    if row is None:
        conn.close()
        raise HTTPException(status_code=404, detail="Medication not found")
    return row


@app.delete("/my-medications/{medication_id}")
def remove_my_medication(
    medication_id: int, user_id: int = Depends(get_current_user_id)
):
    conn = get_connection()
    med = get_my_medication(conn, medication_id, user_id)
    # "Soft delete": we only mark it inactive, so its doses and history stay.
    conn.execute("UPDATE my_medications SET active = 0 WHERE id = %s", (medication_id,))
    add_history(conn, user_id, "removed", med["drug_id"])
    conn.commit()
    conn.close()
    return {"message": "Removed"}


@app.post("/my-medications/{medication_id}/take", status_code=201)
def take_dose(medication_id: int, user_id: int = Depends(get_current_user_id)):
    conn = get_connection()
    med = get_my_medication(conn, medication_id, user_id)
    conn.execute(
        "INSERT INTO doses_taken (my_medication_id) VALUES (%s)", (medication_id,)
    )
    # V2: one pill less. "pills_left > 0" keeps it from going below 0,
    # and a NULL count (unknown) is left alone.
    conn.execute(
        "UPDATE my_medications SET pills_left = pills_left - 1 WHERE id = %s AND pills_left > 0",
        (medication_id,),
    )
    add_history(conn, user_id, "took", med["drug_id"])
    conn.commit()
    conn.close()
    return {"message": "Dose saved"}


@app.put("/my-medications/{medication_id}/pills")
def set_pills_left(
    medication_id: int, data: PillsData, user_id: int = Depends(get_current_user_id)
):
    # V2: the user counted the pills, or bought a new pack (a refill).
    conn = get_connection()
    med = get_my_medication(conn, medication_id, user_id)
    conn.execute(
        "UPDATE my_medications SET pills_left = %s WHERE id = %s",
        (data.pills_left, medication_id),
    )
    add_history(conn, user_id, "refilled", med["drug_id"])
    conn.commit()
    conn.close()
    return {"pills_left": data.pills_left}


# ---------- History ----------


@app.get("/history")
def get_history(user_id: int = Depends(get_current_user_id)):
    conn = get_connection()
    rows = conn.execute(
        """
        SELECT h.action, h.created_at, d.name AS drug_name
        FROM history h
        LEFT JOIN drugs d ON d.id = h.drug_id
        WHERE h.user_id = %s
        ORDER BY h.id DESC
        """,
        (user_id,),
    ).fetchall()
    conn.close()
    return [dict(row) for row in rows]


# ---------- Expiry alerts ----------


def days_until(expiry_date) -> int:
    # expiry_date is already a date (Postgres DATE), so we can subtract directly.
    return (expiry_date - date.today()).days


@app.get("/alerts/expiry")
def expiry_alerts(user_id: int = Depends(get_current_user_id)):
    rows = list_my_medications(user_id)
    alerts = []
    for med in rows:
        days_left = days_until(med["expiry_date"])
        if days_left <= EXPIRY_ALERT_DAYS:
            alerts.append(
                {
                    "id": med["id"],
                    "name": med["name"],
                    "expiry_date": med["expiry_date"],
                    "days_left": days_left,  # negative = already expired
                    "expired": days_left < 0,
                }
            )
    return alerts


# ---------- Dangerous mix alerts (V2) ----------


@app.get("/alerts/interactions")
def interaction_alerts(user_id: int = Depends(get_current_user_id)):
    conn = get_connection()
    # "mine" = the drugs in my list. Join it twice to the interactions table
    # to find every risky pair where BOTH drugs are mine.
    rows = conn.execute(
        f"""
        WITH mine AS (
            SELECT DISTINCT b.drug_id
            FROM my_medications m
            JOIN bottles b ON b.id = m.bottle_id
            WHERE m.user_id = %s AND m.active = 1
        )
        SELECT da.name AS drug_a, db.name AS drug_b, i.severity, i.message
        FROM interactions i
        JOIN mine ma ON ma.drug_id = i.drug_a_id
        JOIN mine mb ON mb.drug_id = i.drug_b_id
        JOIN drugs da ON da.id = i.drug_a_id
        JOIN drugs db ON db.id = i.drug_b_id
        ORDER BY {SEVERITY_ORDER}
        """,
        (user_id,),
    ).fetchall()
    conn.close()
    return [dict(row) for row in rows]


# ---------- Shopping list (V2) ----------


@app.get("/shopping-list")
def get_shopping_list(user_id: int = Depends(get_current_user_id)):
    items = []
    # 1. Drugs the server adds by itself: running low, or expiring soon.
    #    They are worked out each time, so they leave the list by themselves
    #    after a refill (PUT .../pills) or when the drug is removed.
    for med in list_my_medications(user_id):
        days_left = days_until(med["expiry_date"])
        if med["pills_left"] is not None and med["pills_left"] <= LOW_PILLS:
            reason = f"Only {med['pills_left']} pills left"
        elif days_left < 0:
            reason = "Expired"
        elif days_left <= EXPIRY_ALERT_DAYS:
            reason = f"Expires in {days_left} days"
        else:
            continue
        items.append({"id": None, "item": med["name"], "reason": reason, "auto": True,
                      "my_medication_id": med["id"]})

    # 2. Things the user typed in.
    conn = get_connection()
    rows = conn.execute(
        "SELECT id, item FROM shopping_list WHERE user_id = %s ORDER BY id", (user_id,)
    ).fetchall()
    conn.close()
    for row in rows:
        items.append({"id": row["id"], "item": row["item"], "reason": None, "auto": False,
                      "my_medication_id": None})
    return items


@app.post("/shopping-list", status_code=201)
def add_shopping_item(data: ShoppingItemData, user_id: int = Depends(get_current_user_id)):
    conn = get_connection()
    new = conn.execute(
        "INSERT INTO shopping_list (user_id, item) VALUES (%s, %s) RETURNING id",
        (user_id, data.item.strip()),
    ).fetchone()
    conn.commit()
    conn.close()
    return {"id": new["id"]}


@app.delete("/shopping-list/{item_id}")
def remove_shopping_item(item_id: int, user_id: int = Depends(get_current_user_id)):
    # "Bought it": delete the row. user_id in the WHERE means
    # nobody can delete someone else's item.
    conn = get_connection()
    deleted = conn.execute(
        "DELETE FROM shopping_list WHERE id = %s AND user_id = %s RETURNING id",
        (item_id, user_id),
    ).fetchone()
    conn.commit()
    conn.close()
    if deleted is None:
        raise HTTPException(status_code=404, detail="Item not found")
    return {"message": "Removed"}


# ---------- Reminders (V2) ----------


def get_zone(tz: str) -> ZoneInfo:
    # tz is a name like "Asia/Jerusalem". The app sends it, so the server
    # knows what "08:00" means for this user.
    try:
        return ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError):
        raise HTTPException(status_code=400, detail="Unknown time zone")


def utc_naive(local: datetime, zone: ZoneInfo) -> datetime:
    # Local time -> UTC, without the zone attached, like the TIMESTAMP columns.
    return local.replace(tzinfo=zone).astimezone(timezone.utc).replace(tzinfo=None)


def local_naive(utc: datetime, zone: ZoneInfo) -> datetime:
    # UTC from the database -> the user's local time.
    return utc.replace(tzinfo=timezone.utc).astimezone(zone).replace(tzinfo=None)


def reminders_for_day(conn, user_id: int, day: date, zone: ZoneInfo, now: datetime):
    """Every reminder for one day, each with a status:
    taken, due (time passed, not taken yet), upcoming, or missed (a past day)."""
    reminders = conn.execute(
        """
        SELECT r.id, r.time, r.my_medication_id, d.name, m.dose
        FROM reminders r
        JOIN my_medications m ON m.id = r.my_medication_id
        JOIN bottles b ON b.id = m.bottle_id
        JOIN drugs d ON d.id = b.drug_id
        WHERE m.user_id = %s AND m.active = 1 AND %s = ANY(r.days)
        ORDER BY r.time, r.id
        """,
        (user_id, day.weekday()),
    ).fetchall()

    # The doses taken on this day (from local midnight to the next midnight).
    start = datetime.combine(day, time.min)
    end = start + timedelta(days=1)
    doses = conn.execute(
        """
        SELECT dt.my_medication_id, dt.taken_at
        FROM doses_taken dt
        JOIN my_medications m ON m.id = dt.my_medication_id
        WHERE m.user_id = %s AND dt.taken_at >= %s AND dt.taken_at < %s
        """,
        (user_id, utc_naive(start, zone), utc_naive(end, zone)),
    ).fetchall()
    taken_times = {}  # my_medication_id -> local times the user took it
    for dose in doses:
        taken_times.setdefault(dose["my_medication_id"], []).append(
            local_naive(dose["taken_at"], zone)
        )

    # Which dose belongs to which reminder? Each reminder owns the time from
    # EARLY_MINUTES before it until EARLY_MINUTES before the next reminder of the
    # same drug. The first one starts at midnight, the last one ends at midnight.
    # So taking the morning pill at 07:30 never counts for the evening reminder.
    early = timedelta(minutes=EARLY_MINUTES)
    result = []
    for r in reminders:
        same_drug = [x for x in reminders if x["my_medication_id"] == r["my_medication_id"]]
        i = same_drug.index(r)
        reminder_at = datetime.combine(day, r["time"])
        window_start = start if i == 0 else reminder_at - early
        if i + 1 < len(same_drug):
            window_end = datetime.combine(day, same_drug[i + 1]["time"]) - early
        else:
            window_end = end
        taken = [t for t in taken_times.get(r["my_medication_id"], [])
                 if window_start <= t < window_end]

        if taken:
            status = "taken"
        elif reminder_at > now:
            status = "upcoming"
        elif day < now.date():
            status = "missed"
        else:
            status = "due"
        result.append({
            "id": r["id"], "my_medication_id": r["my_medication_id"], "name": r["name"],
            "dose": r["dose"], "time": r["time"], "status": status,
            "taken_at": min(taken) if taken else None,
        })
    return result


def local_now(zone: ZoneInfo, now: datetime | None) -> datetime:
    # "now" can be sent by the tests, to try any time of day.
    # The app leaves it out, and the server uses the real time.
    if now is None:
        return datetime.now(zone).replace(tzinfo=None)
    return now.replace(tzinfo=None)


@app.get("/reminders")
def list_reminders(user_id: int = Depends(get_current_user_id)):
    conn = get_connection()
    rows = conn.execute(
        """
        SELECT r.id, r.my_medication_id, r.time, r.days, d.name
        FROM reminders r
        JOIN my_medications m ON m.id = r.my_medication_id
        JOIN bottles b ON b.id = m.bottle_id
        JOIN drugs d ON d.id = b.drug_id
        WHERE m.user_id = %s AND m.active = 1
        ORDER BY r.time
        """,
        (user_id,),
    ).fetchall()
    conn.close()
    return [dict(row) for row in rows]


@app.post("/reminders", status_code=201)
def add_reminder(data: ReminderData, user_id: int = Depends(get_current_user_id)):
    conn = get_connection()
    get_my_medication(conn, data.my_medication_id, user_id)  # 404 if it is not mine
    days = sorted(set(data.days))  # [0, 0, 2] -> [0, 2]
    new = conn.execute(
        "INSERT INTO reminders (my_medication_id, time, days) VALUES (%s, %s, %s) RETURNING id",
        (data.my_medication_id, data.time, days),
    ).fetchone()
    conn.commit()
    conn.close()
    return {"id": new["id"]}


@app.delete("/reminders/{reminder_id}")
def remove_reminder(reminder_id: int, user_id: int = Depends(get_current_user_id)):
    conn = get_connection()
    # DELETE ... USING joins another table, so only the owner's reminder is deleted.
    deleted = conn.execute(
        """
        DELETE FROM reminders r
        USING my_medications m
        WHERE r.id = %s AND m.id = r.my_medication_id AND m.user_id = %s
        RETURNING r.id
        """,
        (reminder_id, user_id),
    ).fetchone()
    conn.commit()
    conn.close()
    if deleted is None:
        raise HTTPException(status_code=404, detail="Reminder not found")
    return {"message": "Removed"}


@app.get("/reminders/today")
def reminders_today(
    tz: str = "UTC", now: datetime | None = None,
    user_id: int = Depends(get_current_user_id),
):
    zone = get_zone(tz)
    today_now = local_now(zone, now)
    conn = get_connection()
    result = reminders_for_day(conn, user_id, today_now.date(), zone, today_now)
    conn.close()
    return result


@app.get("/reminders/due")
def reminders_due(
    tz: str = "UTC", now: datetime | None = None,
    user_id: int = Depends(get_current_user_id),
):
    # The app asks this every minute and shows a pop-up for each one.
    return [r for r in reminders_today(tz, now, user_id) if r["status"] == "due"]


# ---------- Daily log (V2) ----------


@app.get("/daily-log/{day}")
def get_daily_log(
    day: date, tz: str = "UTC", now: datetime | None = None,
    user_id: int = Depends(get_current_user_id),
):
    # One day: my mood and note, and each reminder taken or missed.
    zone = get_zone(tz)
    conn = get_connection()
    log = conn.execute(
        "SELECT mood, note FROM daily_logs WHERE user_id = %s AND day = %s", (user_id, day)
    ).fetchone()
    reminders = reminders_for_day(conn, user_id, day, zone, local_now(zone, now))
    conn.close()
    return {
        "day": day,
        "mood": log["mood"] if log else None,
        "note": log["note"] if log else None,
        "reminders": reminders,
        "taken": sum(r["status"] == "taken" for r in reminders),
        "missed": sum(r["status"] == "missed" for r in reminders),
    }


@app.put("/daily-log/{day}")
def save_daily_log(
    day: date, data: DailyLogData, user_id: int = Depends(get_current_user_id)
):
    conn = get_connection()
    # "Upsert": add the day's row, or if it is already there (same user and day),
    # update it instead. EXCLUDED means "the values we just tried to insert".
    conn.execute(
        """
        INSERT INTO daily_logs (user_id, day, mood, note) VALUES (%s, %s, %s, %s)
        ON CONFLICT (user_id, day) DO UPDATE SET mood = EXCLUDED.mood, note = EXCLUDED.note
        """,
        (user_id, day, data.mood, data.note),
    )
    conn.commit()
    conn.close()
    return {"day": day, "mood": data.mood, "note": data.note}
