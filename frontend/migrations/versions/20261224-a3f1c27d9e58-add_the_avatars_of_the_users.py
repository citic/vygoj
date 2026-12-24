""" add the avatars of the users

Revision ID: a3f1c27d9e58
Revises: bfb7eac685c6
Create Date: 2026-12-24 17:20:31.402177 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = 'a3f1c27d9e58'
down_revision = 'bfb7eac685c6'
branch_labels = None
depends_on = None

def upgrade():
    """ Change the schema of the previous revision to this one """
    op.add_column('users', sa.Column('avatar_guid', sa.String(length=32), nullable=True))
    op.create_unique_constraint(op.f('users_avatar_guid_key'), 'users', ['avatar_guid'])

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one """
    op.drop_constraint(op.f('users_avatar_guid_key'), 'users', type_='unique')
    op.drop_column('users', 'avatar_guid')
