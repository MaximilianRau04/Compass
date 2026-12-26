"""neutral source for ai assistants

Revision ID: d4e5f6a7b8c9
Revises: c3d4e5f6a7b8
Create Date: 2026-12-26 17:00:00.000000+00:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "d4e5f6a7b8c9"
down_revision: str | None = "c3d4e5f6a7b8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# emails.triage keeps "claude": there it is the Anthropic API.
COLUMNS = (
    ("task_events", "actor"),
    ("briefs", "actor"),
    ("notes", "source"),
    ("bank_transactions", "category_source"),
    ("push_sent", "topic"),
)


def _rename(old: str, new: str) -> None:
    op.execute(f"ALTER TYPE task_source RENAME VALUE '{old}' TO '{new}'")
    for table, column in COLUMNS:
        op.execute(f"UPDATE {table} SET {column} = '{new}' WHERE {column} = '{old}'")
    op.execute(f"UPDATE push_subscriptions SET topics = array_replace(topics, '{old}', '{new}')")


def upgrade() -> None:
    _rename("claude", "ai")


def downgrade() -> None:
    _rename("ai", "claude")
