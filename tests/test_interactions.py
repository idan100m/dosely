from helpers import client, login_as


def add(headers, nfc_code):
    response = client.post("/my-medications", headers=headers, json={"nfc_code": nfc_code})
    assert response.status_code == 201
    return response.json()


def test_scan_warns_about_a_risky_mix():
    headers = login_as("mix1@test.com")
    add(headers, "NFC-007")  # Warfarin is in my list

    # Scanning aspirin warns: aspirin + warfarin = high risk
    warnings = client.get("/scan/NFC-006", headers=headers).json()["warnings"]
    assert len(warnings) == 1
    assert warnings[0]["with_drug"] == "Warfarin"
    assert warnings[0]["severity"] == "high"


def test_safe_drug_has_no_warnings():
    headers = login_as("mix2@test.com")
    add(headers, "NFC-007")  # Warfarin
    # Vitamin D3 has no risky pair in the demo data
    assert client.get("/scan/NFC-005", headers=headers).json()["warnings"] == []


def test_add_returns_warnings_but_still_adds():
    headers = login_as("mix3@test.com")
    add(headers, "NFC-006")  # Aspirin
    # Adding ibuprofen warns (medium), but the drug is still added
    result = add(headers, "NFC-002")
    assert [w["severity"] for w in result["warnings"]] == ["medium"]
    assert len(client.get("/my-medications", headers=headers).json()) == 2


def test_alerts_list_every_risky_pair_most_dangerous_first():
    headers = login_as("mix4@test.com")
    for code in ["NFC-001", "NFC-002", "NFC-006", "NFC-007"]:
        add(headers, code)  # Paracetamol, Ibuprofen, Aspirin, Warfarin
    alerts = client.get("/alerts/interactions", headers=headers).json()
    # 4 risky pairs among these drugs: 2 high, 1 medium, 1 low, in that order
    assert [a["severity"] for a in alerts] == ["high", "high", "medium", "low"]


def test_removed_drug_stops_warning():
    headers = login_as("mix5@test.com")
    add(headers, "NFC-006")  # Aspirin
    warfarin = add(headers, "NFC-007")
    assert len(client.get("/alerts/interactions", headers=headers).json()) == 1
    client.delete(f"/my-medications/{warfarin['id']}", headers=headers)
    assert client.get("/alerts/interactions", headers=headers).json() == []


def test_other_users_drugs_do_not_count():
    someone = login_as("mix6@test.com")
    add(someone, "NFC-007")  # Warfarin, but in someone else's list
    me = login_as("mix7@test.com")
    assert client.get("/scan/NFC-006", headers=me).json()["warnings"] == []
