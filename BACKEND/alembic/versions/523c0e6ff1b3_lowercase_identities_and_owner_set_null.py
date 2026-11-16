"""lowercase identities and owner set null

Revision ID: 523c0e6ff1b3
Revises: b8456991dc1b
Create Date: 2026-10-09 21:09:11.295493

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '523c0e6ff1b3'
down_revision: Union[str, Sequence[str], None] = 'b8456991dc1b'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _drop_owner_fk() -> None:
    # Older databases carry Postgres' default FK name, fresh ones the
    # naming-convention name, so look the constraint up rather than assume it.
    for fk in sa.inspect(op.get_bind()).get_foreign_keys('test_results'):
        if fk['constrained_columns'] == ['owner_id']:
            op.drop_constraint(fk['name'], 'test_results', type_='foreignkey')


def upgrade() -> None:
    op.execute("UPDATE users SET username = lower(username), email = lower(email)")
    op.create_check_constraint(op.f('ck_users_username_lowercase'), 'users', 'username = lower(username)')
    op.create_check_constraint(op.f('ck_users_email_lowercase'), 'users', 'email = lower(email)')

    _drop_owner_fk()
    op.create_foreign_key(op.f('fk_test_results_owner_id_users'), 'test_results', 'users',
                          ['owner_id'], ['id'], ondelete='SET NULL')


def downgrade() -> None:
    _drop_owner_fk()
    op.create_foreign_key(op.f('fk_test_results_owner_id_users'), 'test_results', 'users',
                          ['owner_id'], ['id'])

    op.drop_constraint(op.f('ck_users_email_lowercase'), 'users', type_='check')
    op.drop_constraint(op.f('ck_users_username_lowercase'), 'users', type_='check')
