"""restrict user role to known values

Revision ID: 8de566b06a4d
Revises: 523c0e6ff1b3
Create Date: 2026-10-09 21:21:24.014663

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '8de566b06a4d'
down_revision: Union[str, Sequence[str], None] = '523c0e6ff1b3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_check_constraint(op.f('ck_users_role_valid'), 'users',
                               "role IN ('admin', 'tester', 'viewer')")


def downgrade() -> None:
    op.drop_constraint(op.f('ck_users_role_valid'), 'users', type_='check')
