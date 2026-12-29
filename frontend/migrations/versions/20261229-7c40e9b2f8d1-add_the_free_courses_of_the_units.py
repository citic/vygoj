""" add the free courses of the units

Revision ID: 7c40e9b2f8d1
Revises: a94d1c7e5b30
Create Date: 2026-12-29 15:20:31.604518 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = '7c40e9b2f8d1'
down_revision = 'a94d1c7e5b30'
branch_labels = None
depends_on = None

def upgrade():
    """ Change the schema of the previous revision to this one: the academic units have an optional
    code, and a degree of free courses each at most """
    op.add_column('academic_units', sa.Column('code', sa.String(length=12), nullable=True))
    op.create_check_constraint('academic_units_code_check', 'academic_units', "code <> ''")
    op.create_index('degrees_free_key', 'degrees', ['unit_id'], unique=True,
        postgresql_where=sa.text("level = 'free'"))

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one. The degrees of
    free courses become bachelor's degrees, since that revision has no other level for them """
    op.drop_index('degrees_free_key', table_name='degrees',
        postgresql_where=sa.text("level = 'free'"))
    op.execute("UPDATE degrees SET level = 'bachelor' WHERE level = 'free'")
    op.drop_constraint('academic_units_code_check', 'academic_units', type_='check')
    op.drop_column('academic_units', 'code')
