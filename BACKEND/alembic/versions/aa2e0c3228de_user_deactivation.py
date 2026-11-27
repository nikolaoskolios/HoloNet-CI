"""user deactivation

Revision ID: aa2e0c3228de
Revises: 8de566b06a4d
Create Date: 2026-11-27 16:27:46.175805

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'aa2e0c3228de'
down_revision: Union[str, Sequence[str], None] = '8de566b06a4d'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('users', sa.Column('deactivated_at', sa.DateTime(timezone=True), nullable=True))
    # Invariant: an active user has never-been-deactivated state (reactivation clears it).
    op.create_check_constraint(op.f('ck_users_deactivated_implies_inactive'), 'users',
                               'NOT (is_active AND deactivated_at IS NOT NULL)')


def downgrade() -> None:
    op.drop_constraint(op.f('ck_users_deactivated_implies_inactive'), 'users', type_='check')
    op.drop_column('users', 'deactivated_at')
