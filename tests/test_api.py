from datetime import date, timedelta

from helpers import client, login_as


def test_login_wrong_password():
    login_as("a@test.com")
    response = client.post("/login", json={"email": "a@test.com", "password": "wrong"})
    assert response.status_code == 401


def test_protected_route_needs_token():
    assert client.get("/my-medications").status_code in (401, 403)
    bad = {"Authorization": "Bearer not-a-real-token"}
    assert client.get("/my-medications", headers=bad).status_code == 401


def test_full_flow_scan_add_take_remove():
    headers = login_as("b@test.com")

    # Scan a bottle that is not in my list yet. The expiry date comes from the bottle.
    scan = client.get("/scan/NFC-002", headers=headers).json()
    assert scan["bottle"]["name"] == "Ibuprofen"
    assert (
        scan["bottle"]["expiry_date"] == (date.today() + timedelta(days=20)).isoformat()
    )
    assert scan["my_medication_id"] is None

    # Add it: only the dose is sent
    response = client.post(
        "/my-medications",
        headers=headers,
        json={"nfc_code": "NFC-002", "dose": "1 tablet"},
    )
    assert response.status_code == 201
    med_id = response.json()["id"]

    # Adding the same bottle again is refused
    again = client.post(
        "/my-medications", headers=headers, json={"nfc_code": "NFC-002"}
    )
    assert again.status_code == 400

    # Scanning again now says it is in my list
    assert (
        client.get("/scan/NFC-002", headers=headers).json()["my_medication_id"]
        == med_id
    )

    # "I took it"
    assert (
        client.post(f"/my-medications/{med_id}/take", headers=headers).status_code
        == 201
    )
    meds = client.get("/my-medications", headers=headers).json()
    assert meds[0]["last_taken"] is not None
    assert meds[0]["dose"] == "1 tablet"

    # The bottle expires in 20 days -> shows an alert
    alerts = client.get("/alerts/expiry", headers=headers).json()
    assert alerts[0]["days_left"] == 20

    # Remove it
    assert (
        client.delete(f"/my-medications/{med_id}", headers=headers).status_code == 200
    )
    assert client.get("/my-medications", headers=headers).json() == []

    # History, newest first
    actions = [h["action"] for h in client.get("/history", headers=headers).json()]
    assert actions == ["removed", "took", "added"]


def test_expired_and_far_bottles():
    headers = login_as("f@test.com")
    client.post(
        "/my-medications", headers=headers, json={"nfc_code": "NFC-004"}
    )  # expired
    client.post(
        "/my-medications", headers=headers, json={"nfc_code": "NFC-005"}
    )  # far away
    alerts = client.get("/alerts/expiry", headers=headers).json()
    assert len(alerts) == 1
    assert alerts[0]["name"] == "Omeprazole"
    assert alerts[0]["expired"] is True


def test_cannot_touch_another_users_medication():
    owner = login_as("c@test.com")
    med_id = client.post(
        "/my-medications", headers=owner, json={"nfc_code": "NFC-001"}
    ).json()["id"]

    stranger = login_as("d@test.com")
    assert (
        client.post(f"/my-medications/{med_id}/take", headers=stranger).status_code
        == 404
    )
    assert (
        client.delete(f"/my-medications/{med_id}", headers=stranger).status_code == 404
    )


def test_unknown_tag():
    headers = login_as("e@test.com")
    assert client.get("/scan/NFC-999", headers=headers).status_code == 404


def test_an_id_too_big_for_the_database_is_not_found():
    headers = login_as("g@test.com")
    big = 99999999999
    for url in (f"/my-medications/{big}", f"/shopping-list/{big}", f"/reminders/{big}"):
        assert client.delete(url, headers=headers).status_code == 404
