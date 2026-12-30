""" add the service courses of the units

Revision ID: b6d1f04c93e7
Revises: 3f9c62e8a0d4
Create Date: 2026-12-29 20:12:47.318205 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = 'b6d1f04c93e7'
down_revision = '3f9c62e8a0d4'
branch_labels = None
depends_on = None

def upgrade():
    """ Change the schema of the previous revision to this one: an academic unit has a degree of
    service courses at most, as the one of free courses """
    op.drop_index('degrees_free_key', table_name='degrees',
        postgresql_where=sa.text("level = 'free'"))
    op.create_index('degrees_unit_level_key', 'degrees', ['unit_id', 'level'], unique=True,
        postgresql_where=sa.text("level IN ('service', 'free')"))

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one. The degrees of
    service courses become bachelor's degrees, since that revision has no other level for them """
    op.drop_index('degrees_unit_level_key', table_name='degrees',
        postgresql_where=sa.text("level IN ('service', 'free')"))
    op.execute("UPDATE degrees SET level = 'bachelor' WHERE level = 'service'")
    op.create_index('degrees_free_key', 'degrees', ['unit_id'], unique=True,
        postgresql_where=sa.text("level = 'free'"))
