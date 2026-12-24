import hashlib
import json
from datetime import date, datetime, time, timedelta, timezone
from typing import Annotated
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from redis.exceptions import RedisError
from sqlalchemy import and_, any_, case, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import DataError, IntegrityError
from sqlalchemy.orm import Session, aliased, selectinload

from server.cache import CACHE_SECONDS, get_redis
from server.database import get_db, run_migrations
from server.models import (
    Bottle,
    DailyLog,
    DoseTaken,
    Drug,
    DrugName,
    History,
    Interaction,
    MyMedication,
    Reminder,
    ShoppingItem,
    User,
)
from server.security import (
    DUMMY_HASH,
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
# After this many wrong passwords, an email must wait before it can try again.
MAX_LOGIN_FAILS = 5
LOGIN_WAIT_SECONDS = 15 * 60
# The biggest number a Postgres INTEGER can hold, so no row can have a bigger id.
MAX_ID = 2_147_483_647
# The biggest request we accept. Our real requests are much smaller.
MAX_BODY_BYTES = 64 * 1024

app = FastAPI(title="Trufati")
run_migrations()
redis_client = get_redis()


@app.middleware("http")
async def limit_body_size(request: Request, call_next):
    # Refuse a huge request before reading it, so it can't fill the server's memory.
    if "transfer-encoding" in request.headers:
        # Sent in pieces, without saying the size first. 411 = Length Required.
        return JSONResponse({"detail": "Content-Length is required"}, status_code=411)
    if int(request.headers.get("content-length", 0)) > MAX_BODY_BYTES:
        return JSONResponse({"detail": "Request is too big"}, status_code=413)
    return await call_next(request)


# Values that pass the checks below but can't be saved or calculated, like text with
# a NUL character or the year 9999. It is a bad request (422), not a server error (500).
@app.exception_handler(DataError)
@app.exception_handler(UnicodeEncodeError)
@app.exception_handler(OverflowError)
def bad_value(request: Request, error: Exception):
    return JSONResponse({"detail": "Please check what you typed"}, status_code=422)


# ---------- Data the app sends to the server ----------


# Every text has a maximum length, so nobody can fill the database with one request.
Dose = Annotated[str, Field(max_length=200)]
Pills = Annotated[int, Field(ge=0, le=10_000)]


class SignupData(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    # Only a simple check: something, one @, something. No spaces.
    email: str = Field(max_length=254, pattern=r"^[^@\s]+@[^@\s]+$")
    # Only for new accounts. LoginData has no minimum, so old accounts still work.
    password: str = Field(min_length=8, max_length=128)


class LoginData(BaseModel):
    email: str
    password: str


class AddMedicationData(BaseModel):
    nfc_code: str = Field(max_length=100)
    dose: Dose | None = None  # optional, e.g. "1 tablet"
    pills_left: Pills | None = None  # V2, optional, e.g. 30


class AddFoundDrugData(BaseModel):
    drug_id: int
    expiry_date: date  # printed on the box. Pydantic refuses a date like 2027-13-01
    dose: Dose | None = None
    pills_left: Pills | None = None


class PillsData(BaseModel):
    pills_left: Pills  # FastAPI refuses negative numbers with 422


class ShoppingItemData(BaseModel):
    item: str = Field(min_length=1, max_length=200)


# A week day: 0 = Monday ... 6 = Sunday.
WeekDay = Annotated[int, Field(ge=0, le=6)]


class DailyLogData(BaseModel):
    mood: int | None = Field(default=None, ge=1, le=5)  # 1 = bad ... 5 = great
    note: str | None = Field(default=None, max_length=2000)


class ReminderData(BaseModel):
    my_medication_id: int
    time: time  # Pydantic turns "08:00" into a time object, and refuses "25:00"
    days: list[WeekDay] = Field(default=[0, 1, 2, 3, 4, 5, 6], min_length=1, max_length=7)


# ---------- Small helpers ----------


def add_history(db: Session, user_id: int, action: str, drug_id: int):
    db.add(History(user_id=user_id, action=action, drug_id=drug_id))


def check_id(row_id: int, detail: str):
    # An id that does not fit in an INTEGER would make Postgres fail (a 500 error).
    # It cannot exist, so answer 404 like for any other unknown id.
    if abs(row_id) > MAX_ID:
        raise HTTPException(status_code=404, detail=detail)


# ---------- Accounts ----------


@app.post("/signup", status_code=201)
def signup(data: SignupData, db: Session = Depends(get_db)):
    db.add(User(name=data.name, email=data.email, password_hash=hash_password(data.password)))
    try:
        db.commit()
    except IntegrityError:
        # The email column is UNIQUE, so Postgres refuses the same email twice.
        raise HTTPException(status_code=400, detail="Email already registered")
    return {"message": "User created"}


def login_key(email: str):
    # Hash the email, so Redis never holds the email itself.
    return f"login_tries:{hashlib.sha256(email.encode()).hexdigest()}"


def check_login_limit(email: str):
    # Count tries per email, not per IP address: online, every login from the web app
    # comes from our own server, so all the users share one IP address.
    key = login_key(email)
    try:
        # A pipeline sends the commands together, as one step.
        with redis_client.pipeline() as pipe:
            # Start at 0 with an expiry. nx=True: only if the key is not there yet,
            # so more tries never make the wait longer.
            pipe.set(key, 0, ex=LOGIN_WAIT_SECONDS, nx=True)
            pipe.incr(key)
            pipe.ttl(key)  # how many seconds are left
            _, tries, seconds_left = pipe.execute()
    except RedisError:
        # If Redis is down, let people log in without the limit.
        return
    if tries > MAX_LOGIN_FAILS:
        seconds_left = max(seconds_left, 1)
        minutes = (seconds_left + 59) // 60  # round up
        raise HTTPException(
            status_code=429,  # 429 = Too Many Requests
            detail=f"Too many login attempts. Try again in {minutes} min.",
            headers={"Retry-After": str(seconds_left)},
        )


def clear_login_limit(email: str):
    # The password was right: start counting from 0 next time.
    try:
        redis_client.delete(login_key(email))
    except RedisError:
        pass


@app.post("/login")
def login(data: LoginData, db: Session = Depends(get_db)):
    # Count this try before checking the password, so many tries
    # sent at the same moment can't slip past the limit.
    check_login_limit(data.email)
    user = db.scalar(select(User).where(User.email == data.email))
    # Same message for "no such email" and "wrong password",
    # so nobody can find out which emails are registered.
    # Check a password even when there is no such user. Without it, the answer would
    # come back faster, and the time alone would give the secret away.
    password_ok = verify_password(data.password, user.password_hash if user else DUMMY_HASH)
    if user is None or not password_ok:
        raise HTTPException(status_code=401, detail="Wrong email or password")
    clear_login_limit(data.email)
    return {
        "access_token": create_token(user.id),
        "token_type": "bearer",
        "name": user.name,
    }


# ---------- Dangerous mix warnings (V2) ----------

# Sort warnings so the most dangerous come first.
SEVERITY_ORDER = case({"high": 1, "medium": 2}, value=Interaction.severity, else_=3)


def mix_warnings(db: Session, user_id: int, drug_id: int):
    # Is this drug risky with any drug already in my list?
    # Pairs are saved smaller id first, so LEAST/GREATEST puts
    # (this drug, my drug) in the same order as the table.
    rank = SEVERITY_ORDER.label("rank")
    rows = db.execute(
        select(Drug.name, Interaction.severity, Interaction.message, rank)
        .distinct()
        .select_from(MyMedication)
        .join(MyMedication.bottle)
        .join(Bottle.drug)
        .join(
            Interaction,
            and_(
                Interaction.drug_a_id == func.least(drug_id, Bottle.drug_id),
                Interaction.drug_b_id == func.greatest(drug_id, Bottle.drug_id),
            ),
        )
        .where(MyMedication.user_id == user_id, MyMedication.active == 1)
        .order_by(rank)
    )
    return [
        {"with_drug": r.name, "severity": r.severity, "message": r.message}
        for r in rows
    ]


# ---------- Scan a tag ----------


def find_bottle(db: Session, nfc_code: str):
    # First look in Redis. It keeps data in memory, so it answers faster than Postgres.
    key = f"bottle:{nfc_code}"
    cached = redis_client.get(key)
    if cached is not None:
        return json.loads(cached)
    # Not in Redis yet: ask Postgres.
    # The tag is on the bottle. Join drugs to also get the drug's name and info.
    # .mappings() makes each row work like a dict: row["name"].
    row = db.execute(
        select(
            Bottle.id.label("bottle_id"), Bottle.nfc_code, Bottle.expiry_date,
            Drug.id.label("drug_id"), Drug.name, Drug.strength, Drug.instructions,
        )
        .join(Bottle.drug)
        .where(Bottle.nfc_code == nfc_code)
    ).mappings().first()
    if row is None:
        raise HTTPException(status_code=404, detail="Unknown tag")

    bottle = dict(row)
    # Save it in Redis for next time. JSON has no date type,
    # so default=str turns the expiry date into text.
    redis_client.set(key, json.dumps(bottle, default=str), ex=CACHE_SECONDS)
    return bottle


def find_in_my_list(db: Session, user_id: int, bottle_id: int):
    # The id of this bottle in my list, or None if it is not there.
    return db.scalar(
        select(MyMedication.id).where(
            MyMedication.user_id == user_id,
            MyMedication.bottle_id == bottle_id,
            MyMedication.active == 1,
        )
    )


@app.get("/scan/{nfc_code}")
def scan(
    nfc_code: str, user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    bottle = find_bottle(db, nfc_code)
    # my_medication_id tells the app what to offer:
    # None -> "Add to my list", a number -> "Remove from my list".
    return {
        "bottle": bottle,
        "my_medication_id": find_in_my_list(db, user_id, bottle["bottle_id"]),
        # Warn before the user adds it, if it is risky with a drug they already take.
        # (A drug is never risky with itself, so a bottle already in my list gives no warning.)
        "warnings": mix_warnings(db, user_id, bottle["drug_id"]),
    }


# ---------- Search for a medicine ----------


@app.get("/drugs")
def search_drugs(
    search: str = "", user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    # Look in the drug's own name and in its other names, so "Acamol" finds Paracetamol.
    # icontains = "contains", ignoring big and small letters (ILIKE in Postgres).
    # autoescape: a % or _ that the user typed is a normal character, not a wildcard.
    text = search.strip()
    drugs = db.scalars(
        select(Drug)
        .where(or_(
            Drug.name.icontains(text, autoescape=True),
            Drug.other_names.any(DrugName.name.icontains(text, autoescape=True)),
        ))
        .order_by(Drug.name)
        # Load all the other names with one extra query, not one query per drug.
        .options(selectinload(Drug.other_names))
    )
    return [
        {
            "id": drug.id, "name": drug.name, "strength": drug.strength,
            "instructions": drug.instructions,
            "other_names": [other.name for other in drug.other_names],
        }
        for drug in drugs
    ]


# ---------- My medications ----------


@app.get("/my-medications")
def list_my_medications(
    user_id: int = Depends(get_current_user_id), db: Session = Depends(get_db)
):
    # A query inside the query: the last time each drug was taken.
    last_taken = (
        select(func.max(DoseTaken.taken_at))
        .where(DoseTaken.my_medication_id == MyMedication.id)
        .scalar_subquery()
    )
    rows = db.execute(
        select(
            MyMedication.id, MyMedication.dose, MyMedication.pills_left,
            Bottle.nfc_code, Bottle.expiry_date,
            Drug.name, Drug.strength, Drug.instructions,
            last_taken.label("last_taken"),
        )
        .select_from(MyMedication)
        .join(MyMedication.bottle)
        .join(Bottle.drug)
        .where(MyMedication.user_id == user_id, MyMedication.active == 1)
        .order_by(Bottle.expiry_date)
    )
    return [dict(row) for row in rows.mappings()]


@app.post("/my-medications", status_code=201)
def add_my_medication(
    data: AddMedicationData, user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    bottle = find_bottle(db, data.nfc_code)
    if find_in_my_list(db, user_id, bottle["bottle_id"]) is not None:
        raise HTTPException(
            status_code=400, detail="This bottle is already in your list"
        )
    # Check the mix BEFORE adding, so the drug is not compared with itself.
    # We still add it: the user and their doctor decide, the app only warns.
    warnings = mix_warnings(db, user_id, bottle["drug_id"])
    # We save only bottle_id. The expiry date stays in the bottles table,
    # so it is stored in one place only.
    new = MyMedication(user_id=user_id, bottle_id=bottle["bottle_id"],
                       dose=data.dose, pills_left=data.pills_left)
    db.add(new)
    add_history(db, user_id, "added", bottle["drug_id"])
    # Both rows are saved together. After this, new.id is the id Postgres made.
    db.commit()
    return {"id": new.id, "warnings": warnings}


@app.post("/my-medications/from-search", status_code=201)
def add_found_drug(
    data: AddFoundDrugData, user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    # For a box without an NFC tag: the user found the drug in the search
    # and typed the expiry date from the box.
    check_id(data.drug_id, "Drug not found")
    if db.get(Drug, data.drug_id) is None:
        raise HTTPException(status_code=404, detail="Drug not found")
    already = db.scalar(
        select(MyMedication.id)
        .join(MyMedication.bottle)
        .where(
            MyMedication.user_id == user_id,
            MyMedication.active == 1,
            Bottle.drug_id == data.drug_id,
            Bottle.expiry_date == data.expiry_date,
        )
        .limit(1)
    )
    if already is not None:
        raise HTTPException(
            status_code=400, detail="This medicine with this date is already in your list"
        )
    warnings = mix_warnings(db, user_id, data.drug_id)
    # Every medicine in a list needs a bottle. This one has no tag,
    # so give it a random code that nobody can guess and scan.
    bottle = Bottle(nfc_code=f"NO-TAG-{uuid4()}", drug_id=data.drug_id,
                    expiry_date=data.expiry_date)
    new = MyMedication(user_id=user_id, bottle=bottle,
                       dose=data.dose, pills_left=data.pills_left)
    db.add(new)  # SQLAlchemy saves the bottle too, and first
    add_history(db, user_id, "added", data.drug_id)
    db.commit()
    return {"id": new.id, "warnings": warnings}


def get_my_medication(db: Session, medication_id: int, user_id: int) -> MyMedication:
    # Find the medication only if it belongs to this user and is still active.
    # Another user's id gives 404, so nobody can touch someone else's list.
    check_id(medication_id, "Medication not found")
    med = db.scalar(
        select(MyMedication).where(
            MyMedication.id == medication_id,
            MyMedication.user_id == user_id,
            MyMedication.active == 1,
        )
    )
    if med is None:
        raise HTTPException(status_code=404, detail="Medication not found")
    return med


@app.delete("/my-medications/{medication_id}")
def remove_my_medication(
    medication_id: int, user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    med = get_my_medication(db, medication_id, user_id)
    # "Soft delete": we only mark it inactive, so its doses and history stay.
    # Changing the object is enough. SQLAlchemy writes the UPDATE at commit.
    med.active = 0
    add_history(db, user_id, "removed", med.bottle.drug_id)
    db.commit()
    return {"message": "Removed"}


@app.post("/my-medications/{medication_id}/take", status_code=201)
def take_dose(
    medication_id: int, user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    med = get_my_medication(db, medication_id, user_id)
    db.add(DoseTaken(my_medication_id=medication_id))
    # V2: one pill less. "pills_left > 0" keeps it from going below 0,
    # and a NULL count (unknown) is left alone.
    # Postgres does the "minus 1" itself, so two taps at the same moment
    # both count. With med.pills_left -= 1 in Python, one could get lost.
    db.execute(
        update(MyMedication)
        .where(MyMedication.id == medication_id, MyMedication.pills_left > 0)
        .values(pills_left=MyMedication.pills_left - 1)
    )
    add_history(db, user_id, "took", med.bottle.drug_id)
    db.commit()
    return {"message": "Dose saved"}


@app.put("/my-medications/{medication_id}/pills")
def set_pills_left(
    medication_id: int, data: PillsData, user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    # V2: the user counted the pills, or bought a new pack (a refill).
    med = get_my_medication(db, medication_id, user_id)
    med.pills_left = data.pills_left
    add_history(db, user_id, "refilled", med.bottle.drug_id)
    db.commit()
    return {"pills_left": data.pills_left}


# ---------- History ----------


@app.get("/history")
def get_history(
    user_id: int = Depends(get_current_user_id), db: Session = Depends(get_db)
):
    rows = db.execute(
        select(History.action, History.created_at, Drug.name.label("drug_name"))
        .select_from(History)
        .outerjoin(History.drug)
        .where(History.user_id == user_id)
        .order_by(History.id.desc())
    )
    return [dict(row) for row in rows.mappings()]


# ---------- Expiry alerts ----------


def days_until(expiry_date) -> int:
    # expiry_date is already a date (Postgres DATE), so we can subtract directly.
    return (expiry_date - date.today()).days


@app.get("/alerts/expiry")
def expiry_alerts(
    user_id: int = Depends(get_current_user_id), db: Session = Depends(get_db)
):
    rows = list_my_medications(user_id, db)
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
def interaction_alerts(
    user_id: int = Depends(get_current_user_id), db: Session = Depends(get_db)
):
    # "mine" = the drugs in my list. We want every risky pair where BOTH drugs are mine.
    mine = (
        select(Bottle.drug_id)
        .join(MyMedication, MyMedication.bottle_id == Bottle.id)
        .where(MyMedication.user_id == user_id, MyMedication.active == 1)
    )
    # We need the drugs table twice, once for each drug of the pair.
    # aliased() gives each one its own name.
    drug_a, drug_b = aliased(Drug), aliased(Drug)
    rows = db.execute(
        select(
            drug_a.name.label("drug_a"), drug_b.name.label("drug_b"),
            Interaction.severity, Interaction.message,
        )
        .select_from(Interaction)
        .join(drug_a, drug_a.id == Interaction.drug_a_id)
        .join(drug_b, drug_b.id == Interaction.drug_b_id)
        .where(Interaction.drug_a_id.in_(mine), Interaction.drug_b_id.in_(mine))
        .order_by(SEVERITY_ORDER)
    )
    return [dict(row) for row in rows.mappings()]


# ---------- Shopping list (V2) ----------


@app.get("/shopping-list")
def get_shopping_list(
    user_id: int = Depends(get_current_user_id), db: Session = Depends(get_db)
):
    items = []
    # 1. Drugs the server adds by itself: running low, or expiring soon.
    #    They are worked out each time, so they leave the list by themselves
    #    after a refill (PUT .../pills) or when the drug is removed.
    for med in list_my_medications(user_id, db):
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
    typed_in = db.scalars(
        select(ShoppingItem).where(ShoppingItem.user_id == user_id).order_by(ShoppingItem.id)
    )
    for row in typed_in:
        items.append({"id": row.id, "item": row.item, "reason": None, "auto": False,
                      "my_medication_id": None})
    return items


@app.post("/shopping-list", status_code=201)
def add_shopping_item(
    data: ShoppingItemData, user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    new = ShoppingItem(user_id=user_id, item=data.item.strip())
    db.add(new)
    db.commit()
    return {"id": new.id}


@app.delete("/shopping-list/{item_id}")
def remove_shopping_item(
    item_id: int, user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    # "Bought it": delete the row. user_id in the where() means
    # nobody can delete someone else's item.
    check_id(item_id, "Item not found")
    item = db.scalar(
        select(ShoppingItem).where(
            ShoppingItem.id == item_id, ShoppingItem.user_id == user_id
        )
    )
    if item is None:
        raise HTTPException(status_code=404, detail="Item not found")
    db.delete(item)
    db.commit()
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


def reminders_for_day(db: Session, user_id: int, day: date, zone: ZoneInfo, now: datetime):
    """Every reminder for one day, each with a status:
    taken, due (time passed, not taken yet), upcoming, or missed (a past day)."""
    reminders = db.execute(
        select(
            Reminder.id, Reminder.time, Reminder.my_medication_id,
            Drug.name, MyMedication.dose,
        )
        .select_from(Reminder)
        .join(Reminder.my_medication)
        .join(MyMedication.bottle)
        .join(Bottle.drug)
        .where(
            MyMedication.user_id == user_id,
            MyMedication.active == 1,
            day.weekday() == any_(Reminder.days),  # this week day is in the list
        )
        .order_by(Reminder.time, Reminder.id)
    ).all()

    # The doses taken on this day (from local midnight to the next midnight).
    start = datetime.combine(day, time.min)
    end = start + timedelta(days=1)
    doses = db.execute(
        select(DoseTaken.my_medication_id, DoseTaken.taken_at)
        .join(MyMedication, MyMedication.id == DoseTaken.my_medication_id)
        .where(
            MyMedication.user_id == user_id,
            DoseTaken.taken_at >= utc_naive(start, zone),
            DoseTaken.taken_at < utc_naive(end, zone),
        )
    )
    taken_times = {}  # my_medication_id -> local times the user took it
    for dose in doses:
        taken_times.setdefault(dose.my_medication_id, []).append(
            local_naive(dose.taken_at, zone)
        )

    # Which dose belongs to which reminder? Each reminder owns the time from
    # EARLY_MINUTES before it until EARLY_MINUTES before the next reminder of the
    # same drug. The first one starts at midnight, the last one ends at midnight.
    # So taking the morning pill at 07:30 never counts for the evening reminder.
    early = timedelta(minutes=EARLY_MINUTES)
    result = []
    for r in reminders:
        same_drug = [x for x in reminders if x.my_medication_id == r.my_medication_id]
        i = same_drug.index(r)
        reminder_at = datetime.combine(day, r.time)
        window_start = start if i == 0 else reminder_at - early
        if i + 1 < len(same_drug):
            window_end = datetime.combine(day, same_drug[i + 1].time) - early
        else:
            window_end = end
        taken = [t for t in taken_times.get(r.my_medication_id, [])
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
            "id": r.id, "my_medication_id": r.my_medication_id, "name": r.name,
            "dose": r.dose, "time": r.time, "status": status,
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
def list_reminders(
    user_id: int = Depends(get_current_user_id), db: Session = Depends(get_db)
):
    rows = db.execute(
        select(
            Reminder.id, Reminder.my_medication_id, Reminder.time, Reminder.days, Drug.name
        )
        .select_from(Reminder)
        .join(Reminder.my_medication)
        .join(MyMedication.bottle)
        .join(Bottle.drug)
        .where(MyMedication.user_id == user_id, MyMedication.active == 1)
        .order_by(Reminder.time)
    )
    return [dict(row) for row in rows.mappings()]


@app.post("/reminders", status_code=201)
def add_reminder(
    data: ReminderData, user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    get_my_medication(db, data.my_medication_id, user_id)  # 404 if it is not mine
    days = sorted(set(data.days))  # [0, 0, 2] -> [0, 2]
    new = Reminder(my_medication_id=data.my_medication_id, time=data.time, days=days)
    db.add(new)
    db.commit()
    return {"id": new.id}


@app.delete("/reminders/{reminder_id}")
def remove_reminder(
    reminder_id: int, user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    check_id(reminder_id, "Reminder not found")
    # Join my_medications to check the owner, so only the owner can delete it.
    reminder = db.scalar(
        select(Reminder)
        .join(Reminder.my_medication)
        .where(Reminder.id == reminder_id, MyMedication.user_id == user_id)
    )
    if reminder is None:
        raise HTTPException(status_code=404, detail="Reminder not found")
    db.delete(reminder)
    db.commit()
    return {"message": "Removed"}


@app.get("/reminders/today")
def reminders_today(
    tz: str = "UTC", now: datetime | None = None,
    user_id: int = Depends(get_current_user_id), db: Session = Depends(get_db),
):
    zone = get_zone(tz)
    today_now = local_now(zone, now)
    return reminders_for_day(db, user_id, today_now.date(), zone, today_now)


@app.get("/reminders/due")
def reminders_due(
    tz: str = "UTC", now: datetime | None = None,
    user_id: int = Depends(get_current_user_id), db: Session = Depends(get_db),
):
    # The app asks this every minute and shows a pop-up for each one.
    return [r for r in reminders_today(tz, now, user_id, db) if r["status"] == "due"]


# ---------- Daily log (V2) ----------


@app.get("/daily-log/{day}")
def get_daily_log(
    day: date, tz: str = "UTC", now: datetime | None = None,
    user_id: int = Depends(get_current_user_id), db: Session = Depends(get_db),
):
    # One day: my mood and note, and each reminder taken or missed.
    zone = get_zone(tz)
    log = db.scalar(select(DailyLog).where(DailyLog.user_id == user_id, DailyLog.day == day))
    reminders = reminders_for_day(db, user_id, day, zone, local_now(zone, now))
    return {
        "day": day,
        "mood": log.mood if log else None,
        "note": log.note if log else None,
        "reminders": reminders,
        "taken": sum(r["status"] == "taken" for r in reminders),
        "missed": sum(r["status"] == "missed" for r in reminders),
    }


@app.put("/daily-log/{day}")
def save_daily_log(
    day: date, data: DailyLogData, user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    # "Upsert": add the day's row, or if it is already there (same user and day),
    # update it instead. "excluded" means "the values we just tried to insert".
    new = insert(DailyLog).values(user_id=user_id, day=day, mood=data.mood, note=data.note)
    db.execute(
        new.on_conflict_do_update(
            index_elements=["user_id", "day"],
            set_={"mood": new.excluded.mood, "note": new.excluded.note},
        )
    )
    db.commit()
    return {"day": day, "mood": data.mood, "note": data.note}
