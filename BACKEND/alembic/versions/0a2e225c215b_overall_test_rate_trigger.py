"""overall_test_rate trigger

Revision ID: 0a2e225c215b
Revises: eaf28a611af0
Create Date: 2026-09-24 15:22:08.847698

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0a2e225c215b'
down_revision: Union[str, Sequence[str], None] = 'eaf28a611af0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION recompute_overall_test_rate() RETURNS TRIGGER AS $$
        BEGIN
            SELECT AVG(
                CASE
                    WHEN (value->>'total')::numeric > 0
                    THEN (
                        (value->>'total')::numeric
                        - (value->>'failed')::numeric
                        - (value->>'errors')::numeric
                        - (value->>'skipped')::numeric
                    ) / (value->>'total')::numeric * 100
                    ELSE NULL
                END
            )
            INTO NEW.overall_test_rate
            FROM jsonb_each(NEW.test_scores);

            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
    """)
    op.execute("""
        CREATE TRIGGER trg_recompute_overall_test_rate
        BEFORE INSERT OR UPDATE OF test_scores ON test_results
        FOR EACH ROW
        EXECUTE FUNCTION recompute_overall_test_rate();
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_recompute_overall_test_rate ON test_results;")
    op.execute("DROP FUNCTION IF EXISTS recompute_overall_test_rate();")
