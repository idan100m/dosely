from helpers import client, login_as


def add(headers, nfc_code, pills_left=None):
    response = client.post(
        "/my-medications", headers=headers,
        json={"nfc_code": nfc_code, "pills_left": pills_left},
    )
    assert response.status_code == 201
    return response.json()["id"]


def pills_of(headers, med_id):
    meds = client.get("/my-medications", headers=headers).json()
    return next(m["pills_left"] for m in meds if m["id"] == med_id)


def test_taking_a_pill_counts_down_and_never_below_zero():
    headers = login_as("shop1@test.com")
    med_id = add(headers, "NFC-001", pills_left=1)
    client.post(f"/my-medications/{med_id}/take", headers=headers)
    assert pills_of(headers, med_id) == 0
    # Taking one more is still saved, but the count stays 0
    assert client.post(f"/my-medications/{med_id}/take", headers=headers).status_code == 201
    assert pills_of(headers, med_id) == 0


def test_unknown_pill_count_stays_unknown():
    headers = login_as("shop2@test.com")
    med_id = add(headers, "NFC-001")  # no pills_left sent
    client.post(f"/my-medications/{med_id}/take", headers=headers)
    assert pills_of(headers, med_id) is None


def test_low_pills_go_on_the_list_and_a_refill_takes_them_off():
    headers = login_as("shop3@test.com")
    med_id = add(headers, "NFC-001", pills_left=5)  # Paracetamol, expires far away
    items = client.get("/shopping-list", headers=headers).json()
    assert items[0]["item"] == "Paracetamol"
    assert items[0]["reason"] == "Only 5 pills left"

    response = client.put(f"/my-medications/{med_id}/pills", headers=headers,
                          json={"pills_left": 30})
    assert response.status_code == 200
    assert client.get("/shopping-list", headers=headers).json() == []


def test_expiring_drug_goes_on_the_list():
    headers = login_as("shop4@test.com")
    add(headers, "NFC-002", pills_left=50)  # Ibuprofen expires in 20 days
    items = client.get("/shopping-list", headers=headers).json()
    assert items[0]["reason"] == "Expires in 20 days"


def test_typed_in_items_can_be_added_and_bought():
    headers = login_as("shop5@test.com")
    item_id = client.post("/shopping-list", headers=headers,
                          json={"item": "Band-aids"}).json()["id"]
    items = client.get("/shopping-list", headers=headers).json()
    assert items == [{"id": item_id, "item": "Band-aids", "reason": None, "auto": False,
                      "my_medication_id": None}]
    assert client.delete(f"/shopping-list/{item_id}", headers=headers).status_code == 200
    assert client.get("/shopping-list", headers=headers).json() == []


def test_bad_values_are_refused():
    headers = login_as("shop6@test.com")
    med_id = add(headers, "NFC-001", pills_left=10)
    assert client.put(f"/my-medications/{med_id}/pills", headers=headers,
                      json={"pills_left": -3}).status_code == 422
    assert client.post("/shopping-list", headers=headers, json={"item": ""}).status_code == 422


def test_cannot_delete_another_users_item():
    owner = login_as("shop7@test.com")
    item_id = client.post("/shopping-list", headers=owner, json={"item": "Tissues"}).json()["id"]
    stranger = login_as("shop8@test.com")
    assert client.delete(f"/shopping-list/{item_id}", headers=stranger).status_code == 404
    assert client.get("/shopping-list", headers=stranger).json() == []
