"""a person's answer to a waiting task

Revision ID: 0012
Revises: 0011
"""

import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None

# A waiting task moves on when a person answers, an open one when it was checked. There is no other
# way, and the time of the answer is not for the program to choose.
CHANGE_STATUS = """
CREATE FUNCTION change_status() RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, public, pg_temp
AS $$
BEGIN
    IF OLD.status = 'waiting' AND NEW.status IN ('open', 'declined') THEN
        IF NEW.status = 'open' AND OLD.plan = '[]' THEN
            RAISE EXCEPTION 'task % has no plan to approve', OLD.id
                USING ERRCODE = 'check_violation';
        END IF;
        NEW.decided_at := now();
    ELSIF OLD.status <> 'open' OR NEW.status NOT IN ('done', 'failed') THEN
        RAISE EXCEPTION 'task % is %, so it cannot become %', OLD.id, OLD.status, NEW.status
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$
"""

KEEP_CLOSED = """
CREATE FUNCTION keep_closed() RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, public, pg_temp
AS $$
BEGIN
    IF OLD.status IN ('refused', 'done', 'failed') THEN
        RAISE EXCEPTION 'task % is already %', OLD.id, OLD.status
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$
"""


def upgrade() -> None:
    op.add_column("tasks", sa.Column("decided_at", sa.DateTime(timezone=True)))
    allow_statuses("open", "waiting", "refused", "declined", "done", "failed")
    replace_trigger("keep_closed", "change_status", CHANGE_STATUS)


def downgrade() -> None:
    replace_trigger("change_status", "keep_closed", KEEP_CLOSED)
    op.execute("UPDATE tasks SET status = 'refused' WHERE status = 'declined'")
    allow_statuses("open", "waiting", "refused", "done", "failed")
    op.drop_column("tasks", "decided_at")


def allow_statuses(*statuses: str) -> None:
    op.drop_constraint(op.f("ck_tasks_status_known"), "tasks")
    op.create_check_constraint(
        op.f("ck_tasks_status_known"), "tasks", sa.column("status").in_(statuses)
    )


def replace_trigger(old: str, new: str, function: str) -> None:
    op.execute(f"DROP TRIGGER {old} ON tasks")
    op.execute(f"DROP FUNCTION {old}()")
    op.execute(function)
    op.execute(f"REVOKE EXECUTE ON FUNCTION {new}() FROM PUBLIC")
    op.execute(
        f"CREATE TRIGGER {new} BEFORE UPDATE OF status ON tasks "
        f"FOR EACH ROW EXECUTE FUNCTION {new}()"
    )
