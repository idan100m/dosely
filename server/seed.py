from datetime import date, timedelta

from sqlalchemy import select

from server.database import SessionLocal, create_tables
from server.models import Bottle, Drug, Interaction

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
    # Every "is None" check below skips a row that is already there,
    # so running the script twice does not make duplicates.
    with SessionLocal() as db:
        drugs = {}  # drug name -> Drug object
        for name, strength, instructions in DRUGS:
            drug = db.scalar(select(Drug).where(Drug.name == name))
            if drug is None:
                drug = Drug(name=name, strength=strength, instructions=instructions)
                db.add(drug)
            drugs[name] = drug
        # flush sends the new drugs to Postgres now, so they get their ids.
        db.flush()

        for nfc_code, drug_name, days in BOTTLES:
            if db.scalar(select(Bottle).where(Bottle.nfc_code == nfc_code)) is None:
                expiry = date.today() + timedelta(days=days)
                db.add(Bottle(nfc_code=nfc_code, drug_id=drugs[drug_name].id, expiry_date=expiry))

        for name_1, name_2, severity, message in INTERACTIONS:
            # Save the smaller id first, as the table's CHECK requires.
            id_a, id_b = sorted([drugs[name_1].id, drugs[name_2].id])
            pair = select(Interaction).where(
                Interaction.drug_a_id == id_a, Interaction.drug_b_id == id_b
            )
            if db.scalar(pair) is None:
                db.add(Interaction(drug_a_id=id_a, drug_b_id=id_b,
                                   severity=severity, message=message))
        db.commit()

if __name__ == "__main__":
    create_tables()
    seed()
    print("Demo drugs, bottles and interactions added!")
