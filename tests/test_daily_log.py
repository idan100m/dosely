from helpers import client, login_as
from test_reminders import add_med, add_reminder, take_at

DAY = "2026-03-02"  # a Monday


def test_save_and_change_the_days_mood_and_note():
    headers = login_as("log1@test.com")
    response = client.put(f"/daily-log/{DAY}", headers=headers,
                          json={"mood": 4, "note": "Slept well"})
    assert response.status_code == 200
    # Saving the same day again updates it, it does not make a second row
    client.put(f"/daily-log/{DAY}", headers=headers, json={"mood": 2, "note": "Headache"})
    log = client.get(f"/daily-log/{DAY}", headers=headers).json()
    assert (log["mood"], log["note"]) == (2, "Headache")


def test_empty_day():
    headers = login_as("log2@test.com")
    log = client.get(f"/daily-log/{DAY}", headers=headers).json()
    assert log == {"day": DAY, "mood": None, "note": None, "reminders": [],
                   "taken": 0, "missed": 0}


def test_past_day_shows_taken_and_missed():
    headers = login_as("log3@test.com")
    med = add_med(headers)
    add_reminder(headers, med, "08:00")
    add_reminder(headers, med, "20:00")
    take_at(headers, med, f"{DAY} 08:02")
    # Looking back the next day: morning taken, evening missed
    log = client.get(f"/daily-log/{DAY}", headers=headers,
                     params={"now": "2026-03-03T10:00"}).json()
    assert [r["status"] for r in log["reminders"]] == ["taken", "missed"]
    assert (log["taken"], log["missed"]) == (1, 1)


def test_bad_mood_and_bad_date_are_refused():
    headers = login_as("log4@test.com")
    assert client.put(f"/daily-log/{DAY}", headers=headers, json={"mood": 9}).status_code == 422
    assert client.get("/daily-log/not-a-date", headers=headers).status_code == 422


def test_each_user_sees_only_their_own_log():
    me = login_as("log5@test.com")
    client.put(f"/daily-log/{DAY}", headers=me, json={"mood": 5, "note": "Mine"})
    other = login_as("log6@test.com")
    assert client.get(f"/daily-log/{DAY}", headers=other).json()["note"] is None
