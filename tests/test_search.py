import csv
from datetime import date, timedelta

from helpers import client, login_as
from sqlalchemy import func, select

from server.database import SessionLocal
from server.models import Bottle, Drug, DrugName, Interaction
from server.seed import MEDICINES_FILE, seed

NEXT_YEAR = (date.today() + timedelta(days=365)).isoformat()


def search(headers, text):
    response = client.get("/drugs", headers=headers, params={"search": text})
    assert response.status_code == 200
    return response.json()


def add_found(headers, drug_id, expiry_date=NEXT_YEAR, **more):
    return client.post("/my-medications/from-search", headers=headers,
                       json={"drug_id": drug_id, "expiry_date": expiry_date, **more})


def test_search_finds_a_drug_by_any_of_its_names():
    headers = login_as("search1@test.com")
    # The real name, a brand name, small letters, part of the name, Hebrew, extra spaces
    for text in ["Paracetamol", "Acamol", "acamol", "acam", "אקמול", " Acamol "]:
        assert [d["name"] for d in search(headers, text)] == ["Paracetamol"], text


def test_search_with_no_match_is_an_empty_list():
    headers = login_as("search2@test.com")
    assert search(headers, "no such medicine") == []
    # In SQL, % means "anything". Here it must be a normal character.
    assert search(headers, "%") == []


def test_empty_search_lists_everything():
    headers = login_as("search3@test.com")
    names = [d["name"] for d in search(headers, "")]
    with open(MEDICINES_FILE, encoding="utf-8", newline="") as file:
        assert {row["name"] for row in csv.DictReader(file)} <= set(names)
    assert len(names) == len(set(names))  # no drug is there twice


def test_search_needs_login():
    assert client.get("/drugs").status_code in (401, 403)


def test_add_a_found_drug_without_a_tag():
    headers = login_as("search4@test.com")
    drug = search(headers, "Acamol")[0]
    response = add_found(headers, drug["id"], dose="1 tablet", pills_left=20)
    assert response.status_code == 201

    meds = client.get("/my-medications", headers=headers).json()
    assert len(meds) == 1
    assert meds[0]["name"] == "Paracetamol"
    assert meds[0]["expiry_date"] == NEXT_YEAR
    assert meds[0]["pills_left"] == 20
    history = client.get("/history", headers=headers).json()
    assert [h["action"] for h in history] == ["added"]

    # The same box again is refused. Another box, with another date, is fine.
    assert add_found(headers, drug["id"]).status_code == 400
    assert add_found(headers, drug["id"], "2030-01-31").status_code == 201


def test_add_a_found_drug_warns_about_a_risky_mix():
    headers = login_as("search5@test.com")
    client.post("/my-medications", headers=headers, json={"nfc_code": "NFC-007"})  # Warfarin
    # Nurofen is a brand name of ibuprofen, so it gets the ibuprofen warning
    drug = search(headers, "Nurofen")[0]
    warnings = add_found(headers, drug["id"]).json()["warnings"]
    assert [(w["with_drug"], w["severity"]) for w in warnings] == [("Warfarin", "high")]


def test_add_refuses_an_unknown_drug_or_a_bad_date():
    headers = login_as("search6@test.com")
    assert add_found(headers, 999999).status_code == 404
    assert add_found(headers, 99999999999).status_code == 404
    drug = search(headers, "Acamol")[0]
    assert add_found(headers, drug["id"], "2027-13-01").status_code == 422


def test_seeding_again_changes_nothing():
    # The online version seeds on every start, so a second run must add no rows
    # and must keep the lists of the users.
    headers = login_as("search7@test.com")
    add_found(headers, search(headers, "Acamol")[0]["id"])

    def count_rows():
        with SessionLocal() as db:
            return [db.scalar(select(func.count()).select_from(table))
                    for table in (Drug, DrugName, Bottle, Interaction)]

    before = count_rows()
    seed()
    assert count_rows() == before
    assert len(client.get("/my-medications", headers=headers).json()) == 1
