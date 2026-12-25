""" rename the director role to staff

A user directs only the units that they head, so the role that they get is the one of the
administrative staff.

Revision ID: 7be1d40f93a8
Revises: 2d7c6e90ab4f
Create Date: 2026-12-25 11:04:52.318476 """
from alembic import op

# Revision identifiers, used by Alembic to apply the migrations in order
revision = '7be1d40f93a8'
down_revision = '2d7c6e90ab4f'
branch_labels = None
depends_on = None

def upgrade():
    """ Change the schema of the previous revision to this one """
    op.execute("UPDATE users SET roles = array_replace(roles, 'director', 'staff')"
        " WHERE 'director' = ANY(roles)")

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one """
    op.execute("UPDATE users SET roles = array_replace(roles, 'staff', 'director')"
        " WHERE 'staff' = ANY(roles)")
