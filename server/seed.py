from datetime import date, timedelta

from server.database import get_connection, create_tables

# Demo drugs: (name, strength, instructions)
DRUGS = [
    ("Paracetamol", "500 mg", "1-2 tablets every 4-6 hours. Max 8 tablets a day."),
    ("Ibuprofen", "400 mg", "1 tablet every 6-8 hours with food."),
    ("Amoxicillin", "500 mg", "1 capsule 3 times a day. Finish the whole course."),
    ("Omeprazole", "20 mg", "1 capsule a day before breakfast."),
    ("Vitamin D3", "1000 IU", "1 tablet a day with a meal."),
    # V2: two drugs that are risky with others, to show the mix warnings.
    ("Aspirin", "100 mg", "1 tablet a day with food."),
    ("Warfarin", "5 mg", "1 tablet a day at the same time. Regular blood tests needed."),
]

# Demo bottles: (code on the NFC tag, drug name, days from today until it expires).
# The dates are counted from today, so the demo always has one expired bottle
# and one that expires soon (inside the 30-day alert window).
BOTTLES = [
    ("NFC-001", "Paracetamol", 400),
    ("NFC-002", "Ibuprofen", 20),     # expires soon -> alert
    ("NFC-003", "Amoxicillin", 90),
    ("NFC-004", "Omeprazole", -5),    # already expired -> alert
    ("NFC-005", "Vitamin D3", 700),
    ("NFC-006", "Aspirin", 300),
    ("NFC-007", "Warfarin", 200),
]

# V2: drug pairs that are dangerous together: (drug, drug, severity, warning).
# A short demo list written by hand from public drug info. It is not medical advice.
INTERACTIONS = [
    ("Warfarin", "Aspirin", "high",
     "Both thin the blood. Taken together they raise the risk of serious bleeding."),
    ("Warfarin", "Ibuprofen", "high",
     "Ibuprofen raises the risk of bleeding, mainly in the stomach, when taken with warfarin."),
    ("Aspirin", "Ibuprofen", "medium",
     "Ibuprofen can stop low-dose aspirin from protecting the heart, and both can hurt the stomach."),
    ("Warfarin", "Paracetamol", "low",
     "Taking paracetamol every day for many days can make warfarin stronger. Ask your doctor."),
]

def seed():
    conn = get_connection()
    for name, strength, instructions in DRUGS:
        # Only add the drug if a drug with this name is not there yet,
        # so running the script twice does not make duplicates.
        if conn.execute("SELECT id FROM drugs WHERE name = %s", (name,)).fetchone() is None:
            conn.execute(
                "INSERT INTO drugs (name, strength, instructions) VALUES (%s, %s, %s)",
                (name, strength, instructions),
            )
    for nfc_code, drug_name, days in BOTTLES:
        drug = conn.execute("SELECT id FROM drugs WHERE name = %s", (drug_name,)).fetchone()
        expiry = date.today() + timedelta(days=days)
        # ON CONFLICT DO NOTHING: skip a bottle whose nfc_code is already in the table.
        conn.execute(
            "INSERT INTO bottles (nfc_code, drug_id, expiry_date) VALUES (%s, %s, %s) "
            "ON CONFLICT (nfc_code) DO NOTHING",
            (nfc_code, drug["id"], expiry),
        )
    for name_1, name_2, severity, message in INTERACTIONS:
        id_1 = conn.execute("SELECT id FROM drugs WHERE name = %s", (name_1,)).fetchone()["id"]
        id_2 = conn.execute("SELECT id FROM drugs WHERE name = %s", (name_2,)).fetchone()["id"]
        # Save the smaller id first, as the table's CHECK requires.
        conn.execute(
            "INSERT INTO interactions (drug_a_id, drug_b_id, severity, message) "
            "VALUES (%s, %s, %s, %s) ON CONFLICT (drug_a_id, drug_b_id) DO NOTHING",
            (min(id_1, id_2), max(id_1, id_2), severity, message),
        )
    conn.commit()
    conn.close()

if __name__ == "__main__":
    create_tables()
    seed()
    print("Demo drugs, bottles and interactions added!")
