import os
import subprocess
import sys

import pytest

from helpers import client, login_as
from server import main

DAY = "/daily-log/2030-01-01"


def add_everything(headers):
    # One row of each personal kind. Returns their ids.
    med = client.post("/my-medications", headers=headers,
                      json={"nfc_code": "NFC-001", "dose": "private", "pills_left": 5})
    med_id = med.json()["id"]
    reminder = client.post("/reminders", headers=headers,
                           json={"my_medication_id": med_id, "time": "08:00"})
    item = client.post("/shopping-list", headers=headers, json={"item": "private"})
    client.put(DAY, headers=headers, json={"mood": 3, "note": "private"})
    return med_id, reminder.json()["id"], item.json()["id"]


def read_everything(headers):
    pages = ("/my-medications", "/reminders", "/shopping-list", "/history", DAY)
    return [client.get(page, headers=headers).json() for page in pages]


def test_a_stranger_cannot_read_or_change_my_data():
    owner, stranger = login_as("sec-a@test.com"), login_as("sec-b@test.com")
    med_id, reminder_id, item_id = add_everything(owner)
    before = read_everything(owner)

    # Reading: the stranger sees only their own, empty, account.
    *lists, day = read_everything(stranger)
    assert lists == [[], [], [], []]
    assert day["note"] is None

    # Changing: the owner's ids do not exist for the stranger.
    for method, url, data in [
        ("DELETE", f"/my-medications/{med_id}", None),
        ("POST", f"/my-medications/{med_id}/take", None),
        ("PUT", f"/my-medications/{med_id}/pills", {"pills_left": 1}),
        ("POST", "/reminders", {"my_medication_id": med_id, "time": "09:00"}),
        ("DELETE", f"/reminders/{reminder_id}", None),
        ("DELETE", f"/shopping-list/{item_id}", None),
    ]:
        assert client.request(method, url, headers=stranger, json=data).status_code == 404

    # Same day, but each user has their own row.
    client.put(DAY, headers=stranger, json={"mood": 1, "note": "mine"})
    assert read_everything(owner) == before


def test_every_route_except_signup_and_login_needs_a_token():
    # Reads the routes from the app itself, so a new route is checked too.
    checked = 0
    for path, methods in main.app.openapi()["paths"].items():
        if path in ("/signup", "/login"):
            continue
        for method in methods:
            assert client.request(method, path).status_code == 401, f"{method} {path}"
            checked += 1
    assert checked > 15


@pytest.mark.parametrize("change", [
    {"password": "short"}, {"password": "x" * 129}, {"email": "no-at-sign"},
    {"email": "a b@test.com"}, {"name": ""}, {"name": "x" * 101}, {"name": "a\0b"},
])
def test_signup_refuses_bad_details(change):
    good = {"name": "Test", "email": "sec-c@test.com", "password": "password-123"}
    assert client.post("/signup", json=good | change).status_code == 422


def test_login_checks_a_password_even_for_an_unknown_email(monkeypatch):
    # If it did not, the faster answer would show that the email is not registered.
    checked = []
    monkeypatch.setattr(main, "verify_password", lambda *args: checked.append(args))
    data = {"email": "sec-nobody@test.com", "password": "password-123"}
    assert client.post("/login", json=data).status_code == 401
    assert len(checked) == 1


def test_values_that_are_too_big_are_refused():
    headers = login_as("sec-d@test.com")

    def add(url, data):
        return client.post(url, headers=headers, json=data).status_code

    assert add("/shopping-list", {"item": "x" * 201}) == 422
    assert add("/my-medications", {"nfc_code": "NFC-001", "dose": "x" * 201}) == 422
    assert add("/my-medications", {"nfc_code": "NFC-001", "pills_left": 10**12}) == 422
    note = client.put(DAY, headers=headers, json={"note": "x" * 2001})
    assert note.status_code == 422


def test_strange_values_are_a_bad_request_not_a_server_error():
    headers = login_as("sec-e@test.com")
    for url in ("/scan/%00", "/drugs?search=%00", "/daily-log/9999-12-31"):
        assert client.get(url, headers=headers).status_code == 422, url


def test_a_huge_request_is_refused():
    data = "x" * (main.MAX_BODY_BYTES + 1)
    assert client.post("/login", content=data).status_code == 413
    # Sent in pieces, so the size is not known.
    assert client.post("/login", content=iter([b"x"])).status_code == 411


def test_the_server_refuses_a_short_secret_key():
    # A new Python, because the key is read only once, when the server starts.
    result = subprocess.run([sys.executable, "-c", "import server.security"],
                            env=os.environ | {"SECRET_KEY": "change-me"},
                            capture_output=True, text=True)
    assert result.returncode != 0
    assert "too short" in result.stderr
