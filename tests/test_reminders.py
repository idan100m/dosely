from datetime import datetime

from sqlalchemy import select

from helpers import client, login_as
from server.database import SessionLocal
from server.models import DoseTaken

# A fixed Monday, so the tests do not depend on today's date or time.
DAY = "2026-03-02"


def add_med(headers, nfc_code="NFC-001"):
    return client.post("/my-medications", headers=headers,
                       json={"nfc_code": nfc_code}).json()["id"]


def add_reminder(headers, med_id, time, days=None):
    body = {"my_medication_id": med_id, "time": time}
    if days is not None:
        body["days"] = days
    response = client.post("/reminders", headers=headers, json=body)
    assert response.status_code == 201
    return response.json()["id"]


def take_at(headers, med_id, utc_time):
    # Press "I took it", then move the dose to a fixed time (saved in UTC),
    # as if the user had pressed it then.
    client.post(f"/my-medications/{med_id}/take", headers=headers)
    with SessionLocal() as db:
        last_dose = db.scalar(
            select(DoseTaken)
            .where(DoseTaken.my_medication_id == med_id)
            .order_by(DoseTaken.id.desc())
            .limit(1)
        )
        last_dose.taken_at = datetime.fromisoformat(utc_time)
        db.commit()


def today(headers, at, tz="UTC"):
    response = client.get("/reminders/today", headers=headers,
                          params={"now": f"{DAY}T{at}", "tz": tz})
    assert response.status_code == 200
    return [r["status"] for r in response.json()]


def test_reminder_is_upcoming_then_due_then_taken():
    headers = login_as("rem1@test.com")
    med = add_med(headers)
    add_reminder(headers, med, "08:00")
    assert today(headers, "07:00") == ["upcoming"]
    assert today(headers, "09:00") == ["due"]
    due = client.get("/reminders/due", headers=headers,
                     params={"now": f"{DAY}T09:00"}).json()
    assert due[0]["name"] == "Paracetamol"

    take_at(headers, med, f"{DAY} 08:10")
    assert today(headers, "09:00") == ["taken"]
    assert client.get("/reminders/due", headers=headers,
                      params={"now": f"{DAY}T09:00"}).json() == []


def test_morning_dose_does_not_count_for_evening():
    headers = login_as("rem2@test.com")
    med = add_med(headers)
    add_reminder(headers, med, "08:00")
    add_reminder(headers, med, "20:00")
    take_at(headers, med, f"{DAY} 08:05")
    assert today(headers, "21:00") == ["taken", "due"]


def test_dose_a_little_early_counts_for_the_next_reminder():
    headers = login_as("rem3@test.com")
    med = add_med(headers)
    add_reminder(headers, med, "08:00")
    add_reminder(headers, med, "20:00")
    take_at(headers, med, f"{DAY} 19:30")  # 30 minutes early for the evening one
    assert today(headers, "21:00") == ["due", "taken"]


def test_reminder_only_on_its_days():
    headers = login_as("rem4@test.com")
    med = add_med(headers)
    add_reminder(headers, med, "08:00", days=[2])  # Wednesdays only
    assert today(headers, "09:00") == []  # DAY is a Monday


def test_time_zone_is_used():
    headers = login_as("rem5@test.com")
    med = add_med(headers)
    add_reminder(headers, med, "08:00")
    # Israel is UTC+2 in March, so 06:10 UTC is 08:10 in Israel.
    take_at(headers, med, f"{DAY} 06:10")
    assert today(headers, "09:00", tz="Asia/Jerusalem") == ["taken"]


def test_list_and_delete_reminders():
    headers = login_as("rem6@test.com")
    med = add_med(headers)
    rem = add_reminder(headers, med, "08:00", days=[0, 0, 4])
    listed = client.get("/reminders", headers=headers).json()
    assert listed[0]["days"] == [0, 4]  # the double 0 is saved once
    assert client.delete(f"/reminders/{rem}", headers=headers).status_code == 200
    assert client.get("/reminders", headers=headers).json() == []


def test_bad_input_is_refused():
    headers = login_as("rem7@test.com")
    med = add_med(headers)
    bad = [{"my_medication_id": med, "time": "25:00"},
           {"my_medication_id": med, "time": "08:00", "days": [7]},
           {"my_medication_id": med, "time": "08:00", "days": []}]
    for body in bad:
        assert client.post("/reminders", headers=headers, json=body).status_code == 422
    assert client.get("/reminders/today", headers=headers,
                      params={"tz": "Mars/Base"}).status_code == 400


def test_cannot_use_another_users_medication_or_reminder():
    owner = login_as("rem8@test.com")
    med = add_med(owner)
    rem = add_reminder(owner, med, "08:00")
    stranger = login_as("rem9@test.com")
    assert client.post("/reminders", headers=stranger,
                       json={"my_medication_id": med, "time": "09:00"}).status_code == 404
    assert client.delete(f"/reminders/{rem}", headers=stranger).status_code == 404
    assert client.get("/reminders", headers=stranger).json() == []
