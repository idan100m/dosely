import csv
from datetime import date, timedelta
from pathlib import Path

from sqlalchemy import select

from server.database import SessionLocal, run_migrations, wait_for_setup_lock
from server.models import Bottle, Drug, DrugName, Interaction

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

# Common medicines for the search, one per line. The file's columns:
# name (the active ingredient), used_for, other_names (split by "|"),
# registration (one brand's number in Israel's Ministry of Health drug registry,
# so anybody can check the line there: https://registries.health.gov.il/Medicines).
# used_for is a short version of the registry's text. The international names,
# like Tylenol, were checked in RxNorm, the US National Library of Medicine's list.
MEDICINES_FILE = Path(__file__).parent / "medicines.csv"


def seed_medicines(db):
    # Read what is already saved with two queries, not one query per medicine:
    # the online database is on another computer, so every query costs time.
    drugs = {drug.name: drug for drug in db.scalars(select(Drug))}
    saved_names = {(row.drug_id, row.name) for row in db.scalars(select(DrugName))}

    with open(MEDICINES_FILE, encoding="utf-8", newline="") as file:
        medicines = list(csv.DictReader(file))
    for medicine in medicines:
        if medicine["name"] not in drugs:
            drug = Drug(
                name=medicine["name"],
                instructions=f"Used for: {medicine['used_for']}. "
                             "Follow the leaflet or your doctor.",
            )
            db.add(drug)
            drugs[drug.name] = drug
    db.flush()  # the new drugs get their ids

    for medicine in medicines:
        drug_id = drugs[medicine["name"]].id
        for name in medicine["other_names"].split("|"):
            if name and (drug_id, name) not in saved_names:
                db.add(DrugName(drug_id=drug_id, name=name))


def seed():
    # Every "is None" check below skips a row that is already there,
    # so running the script twice does not make duplicates.
    with SessionLocal() as db:
        wait_for_setup_lock(db)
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

        seed_medicines(db)
        db.commit()

if __name__ == "__main__":
    run_migrations()
    seed()
    print("Medicines, demo bottles and interactions added!")
