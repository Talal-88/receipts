"""an email can be tried again after a task that failed and changed nothing

Revision ID: 0014
Revises: 0013
"""

import sqlalchemy as sa
from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None

# The index below allows one task per email that did not fail. This adds that a failed one must not
# have paid anything out. Nor can it do so later, because a task that is over stays over.
LIMIT_RETRIES = """
CREATE FUNCTION limit_retries() RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, public, pg_temp
AS $$
BEGIN
    PERFORM FROM change_log JOIN tasks ON tasks.id = change_log.task_id
        WHERE tasks.email_id = NEW.email_id;
    IF FOUND THEN
        RAISE EXCEPTION 'an earlier task for email % has changed the shop', NEW.email_id
            USING ERRCODE = 'unique_violation', CONSTRAINT = 'uq_tasks_email_id';
    END IF;
    RETURN NEW;
END;
$$
"""


def upgrade() -> None:
    op.drop_constraint(op.f("uq_tasks_email_id"), "tasks")
    op.create_index(
        "uq_tasks_email_id",
        "tasks",
        ["email_id"],
        unique=True,
        postgresql_where=sa.text("status <> 'failed'"),
    )
    op.execute(LIMIT_RETRIES)
    op.execute("REVOKE EXECUTE ON FUNCTION limit_retries() FROM PUBLIC")
    op.execute(
        "CREATE TRIGGER limit_retries BEFORE INSERT ON tasks "
        "FOR EACH ROW EXECUTE FUNCTION limit_retries()"
    )


def downgrade() -> None:
    """Only the latest task for an email stays connected to it."""
    op.execute("DROP TRIGGER limit_retries ON tasks")
    op.execute("DROP FUNCTION limit_retries")
    op.drop_index("uq_tasks_email_id", "tasks")
    op.execute(
        "UPDATE tasks SET email_id = NULL WHERE EXISTS "
        "(SELECT FROM tasks later WHERE later.email_id = tasks.email_id AND later.id > tasks.id)"
    )
    op.create_unique_constraint(op.f("uq_tasks_email_id"), "tasks", ["email_id"])
