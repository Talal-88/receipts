"""stop the app login writing log entries for changes that never happened

Revision ID: 0006
Revises: 0005
"""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

# record_change() writes the log with the owner's rights, and Postgres lets everyone attach a
# new function to their own tables. So the app login could make a temporary table called
# "refunds", put the trigger on it and log refunds that never happened. Both halves are closed.


def on_this_database(statement: str) -> None:
    """Rights on a database need its name, which differs between development and tests."""
    op.execute(f"DO $$ BEGIN EXECUTE format('{statement}', current_database()); END $$")


def upgrade() -> None:
    op.execute("REVOKE EXECUTE ON FUNCTION record_change() FROM PUBLIC")
    on_this_database("REVOKE TEMPORARY ON DATABASE %I FROM PUBLIC")


def downgrade() -> None:
    on_this_database("GRANT TEMPORARY ON DATABASE %I TO PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION record_change() TO PUBLIC")
