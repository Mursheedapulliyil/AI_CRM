"""allow the SALES staff role

Revision ID: 7d1e3b9c52aa
Revises: 4a6d28954479
Create Date: 2026-12-16 18:30:00.000000

"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = '7d1e3b9c52aa'
down_revision: Union[str, Sequence[str], None] = '4a6d28954479'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """The role check now accepts SALES as well."""
    op.drop_constraint('ck_staff_users_role', 'staff_users', type_='check')
    op.create_check_constraint('ck_staff_users_role', 'staff_users', "role IN ('ADMIN','SUPPORT','SALES')")


def downgrade() -> None:
    """Back to two roles. Any SALES account must be removed or changed first, or this fails."""
    op.drop_constraint('ck_staff_users_role', 'staff_users', type_='check')
    op.create_check_constraint('ck_staff_users_role', 'staff_users', "role IN ('ADMIN','SUPPORT')")
