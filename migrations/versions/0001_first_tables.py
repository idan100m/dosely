"""first tables

The project started without Alembic, so this has to work on two kinds of database:
- an empty one: it makes all the tables.
- one that already has them, with data: if_not_exists skips every table that is there.
Only this first migration needs that. The next ones can trust that it ran.
"""
import sqlalchemy as sa
from alembic import op

# This migration's number, and the one that must run before it.
revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "drugs",
        sa.Column("id", sa.Integer(), sa.Identity(always=True), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("strength", sa.Text(), nullable=True),
        sa.Column("instructions", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        if_not_exists=True,
    )
    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), sa.Identity(always=True), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("email", sa.Text(), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("email"),
        if_not_exists=True,
    )
    op.create_table(
        "bottles",
        sa.Column("id", sa.Integer(), sa.Identity(always=True), nullable=False),
        sa.Column("nfc_code", sa.Text(), nullable=False),
        sa.Column("drug_id", sa.Integer(), nullable=False),
        sa.Column("expiry_date", sa.Date(), nullable=False),
        sa.ForeignKeyConstraint(["drug_id"], ["drugs.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("nfc_code"),
        if_not_exists=True,
    )
    op.create_table(
        "daily_logs",
        sa.Column("id", sa.Integer(), sa.Identity(always=True), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("mood", sa.Integer(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.CheckConstraint("mood BETWEEN 1 AND 5"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "day"),
        if_not_exists=True,
    )
    op.create_table(
        "drug_names",
        sa.Column("id", sa.Integer(), sa.Identity(always=True), nullable=False),
        sa.Column("drug_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["drug_id"], ["drugs.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("drug_id", "name"),
        if_not_exists=True,
    )
    op.create_table(
        "history",
        sa.Column("id", sa.Integer(), sa.Identity(always=True), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("drug_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=True),
        sa.ForeignKeyConstraint(["drug_id"], ["drugs.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        if_not_exists=True,
    )
    op.create_table(
        "interactions",
        sa.Column("id", sa.Integer(), sa.Identity(always=True), nullable=False),
        sa.Column("drug_a_id", sa.Integer(), nullable=False),
        sa.Column("drug_b_id", sa.Integer(), nullable=False),
        sa.Column("severity", sa.Text(), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.CheckConstraint("drug_a_id < drug_b_id"),
        sa.CheckConstraint("severity IN ('high', 'medium', 'low')"),
        sa.ForeignKeyConstraint(["drug_a_id"], ["drugs.id"]),
        sa.ForeignKeyConstraint(["drug_b_id"], ["drugs.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("drug_a_id", "drug_b_id"),
        if_not_exists=True,
    )
    op.create_table(
        "shopping_list",
        sa.Column("id", sa.Integer(), sa.Identity(always=True), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("item", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        if_not_exists=True,
    )
    op.create_table(
        "my_medications",
        sa.Column("id", sa.Integer(), sa.Identity(always=True), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("bottle_id", sa.Integer(), nullable=False),
        sa.Column("dose", sa.Text(), nullable=True),
        sa.Column("active", sa.Integer(), server_default=sa.text("1"), nullable=True),
        sa.Column("pills_left", sa.Integer(), nullable=True),
        sa.CheckConstraint("pills_left >= 0"),
        sa.ForeignKeyConstraint(["bottle_id"], ["bottles.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        if_not_exists=True,
    )
    op.create_table(
        "doses_taken",
        sa.Column("id", sa.Integer(), sa.Identity(always=True), nullable=False),
        sa.Column("my_medication_id", sa.Integer(), nullable=False),
        sa.Column("taken_at", sa.DateTime(), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=True),
        sa.ForeignKeyConstraint(["my_medication_id"], ["my_medications.id"]),
        sa.PrimaryKeyConstraint("id"),
        if_not_exists=True,
    )
    op.create_table(
        "reminders",
        sa.Column("id", sa.Integer(), sa.Identity(always=True), nullable=False),
        sa.Column("my_medication_id", sa.Integer(), nullable=False),
        sa.Column("time", sa.Time(), nullable=False),
        sa.Column("days", sa.ARRAY(sa.Integer()), server_default=sa.text("'{0,1,2,3,4,5,6}'"), nullable=False),
        sa.CheckConstraint("days <@ ARRAY[0,1,2,3,4,5,6] AND cardinality(days) > 0"),
        sa.ForeignKeyConstraint(["my_medication_id"], ["my_medications.id"]),
        sa.PrimaryKeyConstraint("id"),
        if_not_exists=True,
    )

    # A database from version 1 has my_medications without this column.
    op.execute(
        "ALTER TABLE my_medications "
        "ADD COLUMN IF NOT EXISTS pills_left INTEGER CHECK (pills_left >= 0)"
    )


def downgrade():
    # Going back from here would mean deleting every table with all its data.
    raise RuntimeError("0001 is the first migration, there is nothing to go back to")
