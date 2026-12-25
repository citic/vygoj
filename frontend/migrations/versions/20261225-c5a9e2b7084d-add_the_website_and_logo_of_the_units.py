""" add the website and logo of the units

Revision ID: c5a9e2b7084d
Revises: 7be1d40f93a8
Create Date: 2026-12-25 11:48:09.771530 """
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic to apply the migrations in order
revision = 'c5a9e2b7084d'
down_revision = '7be1d40f93a8'
branch_labels = None
depends_on = None

def upgrade():
    """ Change the schema of the previous revision to this one """
    op.add_column('academic_units', sa.Column('website', sa.String(length=200), nullable=True))
    op.add_column('academic_units', sa.Column('logo_url', sa.String(length=255), nullable=True))
    op.add_column('academic_units', sa.Column('logo_guid', sa.String(length=32), nullable=True))
    op.create_unique_constraint(op.f('academic_units_logo_guid_key'), 'academic_units',
        ['logo_guid'])
    op.create_check_constraint('academic_units_logo_check', 'academic_units',
        'logo_url IS NULL OR logo_guid IS NULL')

def downgrade():
    """ Undo upgrade(): change the schema of this revision back to the previous one """
    op.drop_constraint('academic_units_logo_check', 'academic_units', type_='check')
    op.drop_constraint(op.f('academic_units_logo_guid_key'), 'academic_units', type_='unique')
    op.drop_column('academic_units', 'logo_guid')
    op.drop_column('academic_units', 'logo_url')
    op.drop_column('academic_units', 'website')
