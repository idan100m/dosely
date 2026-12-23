from datetime import date, datetime, time

from sqlalchemy import (
    ARRAY,
    CheckConstraint,
    ForeignKey,
    Identity,
    Integer,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

# One class = one table. One object = one row. One attribute = one column.
# "Mapped[str]" means NOT NULL. "Mapped[str | None]" means the column can be NULL.


class Base(DeclarativeBase):
    # Every model inherits from Base, so SQLAlchemy knows all our tables.
    # Python str becomes TEXT in Postgres.
    type_annotation_map = {str: Text}


def id_column():
    # Postgres makes the id: GENERATED ALWAYS AS IDENTITY.
    return mapped_column(Integer, Identity(always=True), primary_key=True)


def now_column():
    # Postgres fills in the time when the row is added.
    return mapped_column(server_default=func.current_timestamp())


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = id_column()
    name: Mapped[str]
    email: Mapped[str] = mapped_column(unique=True)
    password_hash: Mapped[str]
    created_at: Mapped[datetime | None] = now_column()


class Drug(Base):
    __tablename__ = "drugs"

    id: Mapped[int] = id_column()
    name: Mapped[str]
    strength: Mapped[str | None]
    instructions: Mapped[str | None]

    # Not a column. drug.other_names is the list of this drug's DrugName rows.
    other_names: Mapped[list["DrugName"]] = relationship(order_by="DrugName.id")


class DrugName(Base):
    # The other names of a drug: brand names like Acamol, and Hebrew names.
    # One drug can have many names, so they get their own table.
    __tablename__ = "drug_names"
    __table_args__ = (UniqueConstraint("drug_id", "name"),)

    id: Mapped[int] = id_column()
    drug_id: Mapped[int] = mapped_column(ForeignKey("drugs.id"))
    name: Mapped[str]


class Bottle(Base):
    # One row per real bottle. The NFC tag is on the bottle,
    # so the bottle knows which drug it holds and when it expires.
    __tablename__ = "bottles"

    id: Mapped[int] = id_column()
    nfc_code: Mapped[str] = mapped_column(unique=True)
    drug_id: Mapped[int] = mapped_column(ForeignKey("drugs.id"))
    expiry_date: Mapped[date]

    # Not a column. It lets us write bottle.drug to get the Drug object.
    drug: Mapped[Drug] = relationship()


class MyMedication(Base):
    __tablename__ = "my_medications"

    id: Mapped[int] = id_column()
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    bottle_id: Mapped[int] = mapped_column(ForeignKey("bottles.id"))
    dose: Mapped[str | None]
    active: Mapped[int | None] = mapped_column(server_default=text("1"))
    # V2: how many pills are left in the bottle. NULL = the user did not say.
    pills_left: Mapped[int | None] = mapped_column(CheckConstraint("pills_left >= 0"))

    bottle: Mapped[Bottle] = relationship()


class DoseTaken(Base):
    __tablename__ = "doses_taken"

    id: Mapped[int] = id_column()
    my_medication_id: Mapped[int] = mapped_column(ForeignKey("my_medications.id"))
    taken_at: Mapped[datetime | None] = now_column()


class History(Base):
    __tablename__ = "history"

    id: Mapped[int] = id_column()
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str]
    drug_id: Mapped[int | None] = mapped_column(ForeignKey("drugs.id"))
    created_at: Mapped[datetime | None] = now_column()

    drug: Mapped[Drug | None] = relationship()


class Interaction(Base):
    # V2: pairs of drugs that are dangerous to take together.
    # Each pair is saved once, with the smaller id first (the CHECK makes sure),
    # so "A with B" and "B with A" can never both be in the table.
    __tablename__ = "interactions"
    __table_args__ = (
        CheckConstraint("drug_a_id < drug_b_id"),
        UniqueConstraint("drug_a_id", "drug_b_id"),
    )

    id: Mapped[int] = id_column()
    drug_a_id: Mapped[int] = mapped_column(ForeignKey("drugs.id"))
    drug_b_id: Mapped[int] = mapped_column(ForeignKey("drugs.id"))
    severity: Mapped[str] = mapped_column(
        CheckConstraint("severity IN ('high', 'medium', 'low')")
    )
    message: Mapped[str]


class ShoppingItem(Base):
    # V2: things the user typed in to buy. Drugs that run low or expire
    # are added to the list by the server on the fly, so they are not saved here.
    __tablename__ = "shopping_list"

    id: Mapped[int] = id_column()
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    item: Mapped[str]
    created_at: Mapped[datetime | None] = now_column()


class Reminder(Base):
    # V2: "remind me to take this drug at 08:00 on these days".
    # days holds week days as numbers: 0 = Monday ... 6 = Sunday.
    # The CHECK makes sure only 0-6 can be saved (<@ means "is inside").
    __tablename__ = "reminders"
    __table_args__ = (
        CheckConstraint("days <@ ARRAY[0,1,2,3,4,5,6] AND cardinality(days) > 0"),
    )

    id: Mapped[int] = id_column()
    my_medication_id: Mapped[int] = mapped_column(ForeignKey("my_medications.id"))
    time: Mapped[time]
    days: Mapped[list[int]] = mapped_column(
        ARRAY(Integer), server_default=text("'{0,1,2,3,4,5,6}'")
    )

    my_medication: Mapped[MyMedication] = relationship()


class DailyLog(Base):
    # V2: one row per user per day: how I feel (1-5) and a note.
    # UNIQUE (user_id, day) lets the server "insert or update" in one query.
    __tablename__ = "daily_logs"
    __table_args__ = (UniqueConstraint("user_id", "day"),)

    id: Mapped[int] = id_column()
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    day: Mapped[date]
    mood: Mapped[int | None] = mapped_column(CheckConstraint("mood BETWEEN 1 AND 5"))
    note: Mapped[str | None]
