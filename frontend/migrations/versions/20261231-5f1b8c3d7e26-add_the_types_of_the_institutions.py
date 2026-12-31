""" add the types of the institutions

Revision ID: 5f1b8c3d7e26
Revises: a93e5b07d2c4
Create Date: 2026-12-31 14:05:18.402761 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = '5f1b8c3d7e26'
down_revision = 'a93e5b07d2c4'
branch_labels = None
depends_on = None

def upgrade():
    """ Change the schema of the previous revision to this one. The institutions have no type until
    who manages them chooses it """
    op.add_column('academic_units', sa.Column('institution_type', sa.String(length=16)))
    op.create_check_constraint('academic_units_institution_type_check', 'academic_units',
        'parent_id IS NULL OR institution_type IS NULL')

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one """
    op.drop_constraint('academic_units_institution_type_check', 'academic_units', type_='check')
    op.drop_column('academic_units', 'institution_type')
